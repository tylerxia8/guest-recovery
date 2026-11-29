from unittest.mock import MagicMock

from grok_bot.domain.maintenance_analysis import latest_analysis
from grok_bot.domain.maintenance_plan import PLAN_VERSION


def test_legacy_model_plan_is_never_returned_as_repair_guidance():
    session = MagicMock()
    session.execute.return_value.mappings.return_value.first.return_value = {
        "input_hash": "fixture",
        "result": {
            "source": "model",
            "plan_version": PLAN_VERSION,
            "status": "ready",
            "next_action": "Example retained model text",
        },
    }
    assert latest_analysis(session, "fixture-org", {"id": "fixture-ticket"}) is None


def test_text_priority_label_does_not_override_safety_rules():
    from grok_bot.domain.maintenance import _classify

    assert _classify("Kitchen sink drips. Requested workflow priority: EMERGENCY.") == (False, False)
    assert _classify("I smell gas in the kitchen. Requested workflow priority: ROUTINE.") == (True, False)
