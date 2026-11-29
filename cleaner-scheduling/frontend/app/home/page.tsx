import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight, CalendarCheck, Inbox, MessageSquare, Wrench } from "lucide-react";
import { redirect } from "next/navigation";
import { operationsToolLinks } from "../../lib/operations-login";
import { workspaceSignupEnabled } from "../../lib/session";
import styles from "./workspace-home.module.css";

export const metadata: Metadata = {title: "Workspace home · Lucena Systems"};

export default function WorkspaceHome() {
  if (!workspaceSignupEnabled) redirect("/");
  const tools = [
    {label: "Cleaner", href: "/dashboard", icon: CalendarCheck, detail: "Plan turnovers and manage cleaner availability"},
    ...operationsToolLinks().map(tool => tool.label === "Guest Messages"
      ? {...tool, icon: MessageSquare, detail: "Read guest conversations and follow up on requests"}
      : {...tool, icon: Wrench, detail: "Assign repairs and track their progress"}),
  ];

  return <main className={styles.home}>
    <h1>Workspace home</h1>
    <ul className={styles.directory} aria-label="Operations tools">
      {tools.map(({label, href, icon: Icon, detail}) => {
        const content = <>
          <Icon size={20} aria-hidden="true" />
          <span className={styles.description}><strong>{label}</strong><span>{detail}</span></span>
          <ArrowRight size={20} aria-hidden="true" />
        </>;
        return <li key={label}>
          {href.startsWith("/") ? <>
            <Link href={href} className={styles.row} aria-label={`Open ${label}`}>{content}</Link>
            <div className={styles.cleanerLinks}>
              <Link href="/cleaners">Cleaner roster</Link>
              <Link href="/reservations">Hospitable</Link>
            </div>
          </>
            : <a href={href} className={styles.row} aria-label={`Open ${label}`}>{content}</a>}
        </li>;
      })}
    </ul>
    <Link href="/action-inbox" className={`${styles.row} ${styles.inbox}`}>
      <Inbox size={20} aria-hidden="true" />
      <span className={styles.description}><strong>Action inbox</strong><span>Review requests that need a manager</span></span>
      <ArrowRight size={20} aria-hidden="true" />
    </Link>
  </main>;
}
