import hashlib
import json
import logging
from time import monotonic
from uuid import uuid4

from sqlalchemy import text

from grok_bot.domain.maintenance_guidance import matching_families
from grok_bot.domain.maintenance_history import retrieve_history
from grok_bot.domain.maintenance_issues import apply_chat_updates, reconcile_ticket, sync_issues
from grok_bot.domain.maintenance_plan import PLAN_VERSION, resident_messages, rules_plan
from grok_bot.domain.records import write_audit
from grok_bot.errors import problem

logger = logging.getLogger(__name__)


def fingerprint(ticket):
    value = {key: ticket.get(key) for key in ("description", "messages", "media", "intake", "emergency", "urgent_triage")}
    value["messages"] = [message for message in ticket.get("messages", []) if message.get("author_role", "tenant") != "system"]
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def latest_analysis(session, organization_id, ticket):
    row = session.execute(text("SELECT input_hash, result FROM maintenance_analyses WHERE organization_id = :org AND ticket_id = :ticket ORDER BY created_at DESC, id DESC LIMIT 1"), {"org": organization_id, "ticket": ticket["id"]}).mappings().first()
    if row is None or row["result"].get("source") != "rules":
        return None
    result = dict(row["result"])
    result.setdefault("plan_version", None)
    result.setdefault("trade", None)
    result.setdefault("repair_steps", [])
    if row["input_hash"] != fingerprint(ticket) or result["plan_version"] != PLAN_VERSION:
        result["status"] = "stale"
    return result


def analyze(session, settings, principal, ticket, key, request_id, now):
    started = monotonic()
    params = {"org": principal.organization_id, "ticket": ticket["id"], "actor": principal.user_id, "key": key}
    session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"), {"scope": f"maintenance-analysis:{principal.organization_id}:{principal.user_id}"})
    current = session.execute(text("SELECT status,active_assignment_id,emergency,urgent_triage,availability_windows FROM maintenance_tickets WHERE organization_id=:org AND id=:ticket FOR UPDATE"), params).mappings().one()
    ticket = {**ticket, **dict(current)}
    previous_version = session.scalar(text("SELECT result->>'plan_version' FROM maintenance_analyses WHERE organization_id=:org AND ticket_id=:ticket ORDER BY created_at DESC,id DESC LIMIT 1"), params)
    observed_keys = set(matching_families(" ".join([ticket["description"], *resident_messages(ticket)])))
    human_reply = any(message.get("author_role") in {"manager", "contractor"} for message in ticket.get("messages", []))
    acknowledged = session.scalar(text("SELECT 1 FROM escalations WHERE organization_id=:org AND ticket_id=:ticket AND state='ACKNOWLEDGED' LIMIT 1"), params)
    if previous_version is not None and previous_version != str(PLAN_VERSION) and observed_keys.intersection({"microwave", "hot_water"}) and not ticket.get("active_assignment_id") and not ticket["emergency"] and not human_reply and not acknowledged and not any(media.get("status") == "READY" for media in ticket.get("media", [])) and ticket["status"] in {"INTAKE_OPEN", "MANAGER_REVIEW", "TRIAGE_PENDING", "WAITING_TENANT", "ASSIGNMENT_PENDING"}:
        corrected = rules_plan({**ticket, "status": "TRIAGE_PENDING", "urgent_triage": False, "priority": "ROUTINE_REVIEW_PENDING"})
        if corrected["priority"] == "ROUTINE_REVIEW_PENDING":
            session.execute(text("UPDATE maintenance_tickets SET urgent_triage=false,status='TRIAGE_PENDING',handoff=false WHERE organization_id=:org AND id=:ticket"), params)
            session.execute(text("UPDATE escalations SET state='CANCELED' WHERE organization_id=:org AND ticket_id=:ticket AND state='OPEN'"), params)
            write_audit(session, organization_id=principal.organization_id, actor_id=principal.user_id, action="maintenance.triage_corrected", target_type="maintenance_ticket", target_id=ticket["id"], target_version=None, request_id=request_id, before_state={"status": ticket["status"], "urgent_triage": ticket["urgent_triage"]}, after_state={"status": "TRIAGE_PENDING", "urgent_triage": False, "plan_version": PLAN_VERSION})
            ticket.update(status="TRIAGE_PENDING", urgent_triage=False, priority="ROUTINE_REVIEW_PENDING", handoff=False)
    existing = session.execute(text("SELECT ticket_id FROM maintenance_analyses WHERE organization_id = :org AND actor_id = :actor AND idempotency_key = :key"), params).scalar_one_or_none()
    if existing is not None:
        if str(existing) != ticket["id"]:
            problem(409, "IDEMPOTENCY_CONFLICT", "This request key belongs to another maintenance request.")
        return
    hashed = fingerprint(ticket)
    cached = session.execute(text("SELECT result FROM maintenance_analyses WHERE organization_id = :org AND ticket_id = :ticket AND input_hash = :hashed AND result->>'status' = 'ready' AND result->>'plan_version' = :version AND result->>'source' = 'rules' ORDER BY created_at DESC LIMIT 1"), {**params, "hashed": hashed, "version": str(PLAN_VERSION)}).scalar_one_or_none()
    prior_input = cached is not None
    recent = session.execute(text("SELECT count(*) FROM maintenance_analyses WHERE organization_id = :org AND actor_id = :actor AND created_at > clock_timestamp() - interval '1 minute'"), params).scalar_one()
    if recent >= 6:
        problem(429, "RATE_LIMITED", "Please wait a minute before requesting another analysis.")
    fallback = rules_plan(ticket)
    issue_records = sync_issues(session, principal.organization_id, ticket["id"], fallback["issues"], principal.user_id, now)
    if "tenant" in principal.roles and resident_messages(ticket):
        issue_records = apply_chat_updates(session, principal, ticket["id"], resident_messages(ticket)[-1], now)
    history = retrieve_history(settings.maintenance_history_path, principal.organization_id, [issue["key"] for issue in fallback["issues"]]) if settings.maintenance_history_path and settings.maintenance_history_organization_id == principal.organization_id else []
    # Inbound text, attachments and earlier assistant messages are evidence.
    # Only the application’s rules can drive the chat state or open escalations.
    result = dict(cached) if cached else dict(fallback)
    result["issues"] = fallback["issues"]
    result["historical_examples"] = len(history)
    if fallback["priority"] == "EMERGENCY":
        result.update(priority="EMERGENCY", next_action=fallback["next_action"], repair_steps=fallback["repair_steps"], follow_up=[])
    elif fallback["priority"] == "URGENT_TRIAGE" and result["priority"] == "ROUTINE_REVIEW_PENDING":
        result["priority"] = "URGENT_TRIAGE"
    if result["priority"] == "EMERGENCY" and not ticket["emergency"]:
        from grok_bot.domain.maintenance import GAS_GUIDANCE, SAFETY_MESSAGE, _gas, _mark_emergency

        _mark_emergency(session, principal.organization_id, ticket["id"], principal.user_id, now, safety_context="gas" if _gas(" ".join([ticket["description"], *resident_messages(ticket)])) else "")
        ticket["emergency"] = True
        ticket["safety_message"] = GAS_GUIDANCE if _gas(" ".join([ticket["description"], *resident_messages(ticket)])) else SAFETY_MESSAGE
        hashed = fingerprint(ticket)
    if result["priority"] == "URGENT_TRIAGE" and not ticket["urgent_triage"] and not ticket["emergency"]:
        from grok_bot.domain.maintenance import _open_escalation

        session.execute(text("UPDATE maintenance_tickets SET urgent_triage = true WHERE organization_id = :org AND id = :ticket"), params)
        _open_escalation(session, principal.organization_id, ticket["id"], principal.user_id, now, life_safety=False)
        ticket["urgent_triage"] = True
        hashed = fingerprint(ticket)
    if ticket["emergency"]:
        result["priority"] = "EMERGENCY"
        result["next_action"] = ticket["safety_message"]
        result["repair_steps"] = [ticket["safety_message"], "Have qualified emergency responders or technicians assess the hazard before repair work begins."]
        result["follow_up"] = []
    elif ticket["urgent_triage"] and result["priority"] == "ROUTINE_REVIEW_PENDING":
        result["priority"] = "URGENT_TRIAGE"
    if ticket["urgent_triage"] and not ticket["emergency"]:
        result["follow_up"] = []
        result["next_action"] = "This needs prompt attention from the property manager. Please avoid trying repairs yourself."
    if ticket.get("active_assignment_id"):
        result["follow_up"] = []
    if ticket["verification"] != "VERIFIED" and not ticket["emergency"] and not result["next_action"].startswith("Confirm the property address and unit"):
        result["next_action"] = "Confirm the property address and unit before arranging a visit. " + result["next_action"]
    if issue_records and all(item["status"] == "TENANT_CONFIRMED" for item in issue_records) and not ticket["emergency"]:
        result["follow_up"] = []
        result["next_action"] = "Glad to hear everything is working. I’ve marked the reported problems resolved. Let us know if anything comes back."
    if not result["follow_up"] and not ticket["emergency"] and not ticket["urgent_triage"] and not ticket.get("active_assignment_id") and not (issue_records and all(item["status"] == "TENANT_CONFIRMED" for item in issue_records)):
        result["next_action"] = "Thanks, that helps. The property manager will join you here to take a look."
    result["assistant_stage"] = "triage" if result["follow_up"] else "handoff"
    session.execute(text("INSERT INTO maintenance_analyses (id,organization_id,ticket_id,actor_id,idempotency_key,input_hash,result) VALUES (:id,:org,:ticket,:actor,:key,:hashed,CAST(:result AS jsonb))"), {**params, "id": uuid4(), "hashed": hashed, "result": json.dumps(result)})
    if not prior_input and not ticket.get("active_assignment_id") and ticket.get("status") in {"INTAKE_OPEN", "MANAGER_REVIEW", "TRIAGE_PENDING", "WAITING_TENANT", "ASSIGNMENT_PENDING"}:
        assistant_body = result["next_action"]
        last_message = ticket.get("messages", [])[-1] if ticket.get("messages") else None
        if not last_message or last_message.get("author_role") != "system" or assistant_body not in last_message.get("body", ""):
            session.execute(text("INSERT INTO ticket_messages (id,organization_id,ticket_id,body,author_role,sender_label,media_ids) VALUES (:id,:org,:ticket,:body,'system','Stevie','[]'::jsonb)"), {**params, "id": uuid4(), "body": assistant_body})
    session.execute(text("UPDATE maintenance_tickets SET category=:category,handoff = :handoff, asked_fields = '[]'::jsonb, status = CASE WHEN status IN ('INTAKE_OPEN', 'MANAGER_REVIEW', 'TRIAGE_PENDING', 'WAITING_TENANT') THEN :status ELSE status END WHERE organization_id = :org AND id = :ticket"), {**params, "category": result["category"], "handoff": not bool(result["follow_up"]), "status": "WAITING_TENANT" if result["follow_up"] else "ASSIGNMENT_PENDING"})
    reconcile_ticket(session, principal.organization_id, ticket["id"], principal.user_id, now)
    write_audit(session, organization_id=principal.organization_id, actor_id=principal.user_id, action="maintenance.analyzed", target_type="maintenance_ticket", target_id=ticket["id"], target_version=None, request_id=request_id, before_state=None, after_state={"status": result["status"], "input_hash": hashed, "images_analyzed": result["images_analyzed"], "video_frames_analyzed": result["video_frames_analyzed"], "handoff": not bool(result["follow_up"]), "source": result["source"], "plan_version": PLAN_VERSION})
    logger.info("maintenance_analysis", extra={"request_id": request_id, "analysis_status": result["status"], "analysis_source": result["source"], "historical_examples": len(history), "duration_ms": round((monotonic() - started) * 1000)})


def correct_appliance_urgency(session, principal, settings, now):
    from grok_bot.domain.maintenance import get_ticket

    if not principal.allows("maintenance.manage") or not session.scalar(text("SELECT app_actor_is_manager()")):
        problem(403, "FORBIDDEN", "A property manager is required to correct maintenance triage.")
    org = principal.organization_id
    candidates = session.execute(text("SELECT t.id FROM maintenance_tickets t JOIN LATERAL (SELECT result FROM maintenance_analyses a WHERE a.organization_id=t.organization_id AND a.ticket_id=t.id ORDER BY a.created_at DESC,a.id DESC LIMIT 1) latest ON true WHERE t.organization_id=:org AND t.urgent_triage AND NOT t.emergency AND t.active_assignment_id IS NULL AND t.status NOT IN ('COMPLETED','CLOSED','CANCELED') AND latest.result->>'source'='rules' AND latest.result->>'priority'='URGENT_TRIAGE' AND NOT EXISTS (SELECT 1 FROM media_objects m WHERE m.organization_id=t.organization_id AND m.ticket_id=t.id AND m.status='READY') ORDER BY t.created_at,t.id LIMIT 50 FOR UPDATE OF t SKIP LOCKED"), {"org": org}).scalars().all()
    for ticket_id in candidates:
        ticket = get_ticket(session, org, ticket_id, settings.session_secret, "manager", persist_questions=False)
        corrected = rules_plan({**ticket, "urgent_triage": False, "priority": "ROUTINE_REVIEW_PENDING"})
        keys = {issue["key"] for issue in corrected["issues"]}
        if not keys or not keys.issubset({"microwave", "oven", "dishwasher", "fridge", "laundry"}) or corrected["priority"] != "ROUTINE_REVIEW_PENDING":
            continue
        params = {"org": org, "ticket": ticket_id}
        session.execute(text("UPDATE maintenance_tickets SET urgent_triage=false WHERE organization_id=:org AND id=:ticket"), params)
        session.execute(text("UPDATE escalations SET state='CANCELED' WHERE organization_id=:org AND ticket_id=:ticket AND state='OPEN'"), params)
        sync_issues(session, org, ticket_id, corrected["issues"], principal.user_id, now)
        write_audit(session, organization_id=org, actor_id=principal.user_id, action="maintenance.triage_corrected", target_type="maintenance_ticket", target_id=ticket_id, target_version=None, request_id=str(uuid4()), before_state={"urgent_triage": True}, after_state={"urgent_triage": False, "reason": "An appliance heating reply was incorrectly treated as a separate home-heating outage."})
