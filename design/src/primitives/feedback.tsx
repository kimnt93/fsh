import type { ReactNode } from "react";
import { Button } from "./controls";
import css from "./feedback.module.css";

export type Tone = "default" | "outline" | "mark" | "for" | "against" | "danger";

/** A short status. Its meaning is in the word, never in the color alone. */
export function Badge({ label, tone = "default" }: { label: string; tone?: Tone }) {
  return (
    <span className={css.badge} data-tone={tone} dir="auto">
      {label}
    </span>
  );
}

export interface NoticeProps {
  title: string;
  /** `mark`: something for the owner to do; `danger`: something failed. */
  tone?: "plain" | "mark" | "danger";
  children?: ReactNode;
  action?: { label: string; onPress: () => void } | undefined;
}

/** A message about the state of the screen. A danger notice is an alert; the others are read politely. */
export function Notice({ title, tone = "plain", children, action }: NoticeProps) {
  return (
    <div className={css.notice} data-tone={tone} role={tone === "danger" ? "alert" : "status"}>
      <strong className={css.noticeTitle}>{title}</strong>
      {children ? <div className={css.noticeBody}>{children}</div> : null}
      {action ? <Button label={action.label} variant="secondary" onPress={action.onPress} /> : null}
    </div>
  );
}

/** Placeholders in the shape of what is coming; announced once by the label. */
export function Skeleton({ label, rows = 3, shape = "rows" }: { label: string; rows?: number; shape?: "rows" | "text" | "block" }) {
  return (
    <div className={css.skeleton} data-shape={shape} role="status" aria-label={label} aria-busy="true">
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className={css.skeletonRow} aria-hidden="true" />
      ))}
    </div>
  );
}
