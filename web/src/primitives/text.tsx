import type { ReactNode } from "react";
import css from "./text.module.css";

export interface TextProps {
  children: ReactNode;
  variant?: "body" | "small" | "number" | "lead";
  tone?: "default" | "muted" | "for" | "against" | "danger";
  weight?: "regular" | "medium" | "bold";
  /** Cut the text after this many lines; the whole text stands one level deeper. */
  lines?: number | undefined;
  /** Read the text out when it changes, politely: a count or a status that updates live. */
  announce?: boolean;
}

/** All text is inside Text or Heading. The direction follows the text, so a right-to-left name keeps
 * its order inside a left-to-right line. */
export function Text(props: TextProps) {
  const { children, variant = "body", tone = "default", weight = "regular", lines } = props;
  return (
    <span
      dir="auto"
      role={props.announce ? "status" : undefined}
      className={css.text}
      data-variant={variant}
      data-tone={tone}
      data-weight={weight}
      data-lines={lines}
      style={lines ? { WebkitLineClamp: lines } : undefined}
    >
      {children}
    </span>
  );
}

/** A title inside a section. The screen title (level 1) belongs to Screen, level 2 to Section. */
export function Heading({ children, level = 3 }: { children: ReactNode; level?: 2 | 3 | 4 }) {
  const Tag = `h${level}` as const;
  return (
    <Tag className={css.heading} dir="auto">
      {children}
    </Tag>
  );
}

/** Somebody else's words: always the serif, always between quotation marks, always plain text. */
export function Quote({ children, lines, struck = false }: { children: string; lines?: number | undefined; struck?: boolean }) {
  return (
    <blockquote className={css.quote} data-struck={struck || undefined}>
      <span dir="auto" className={css.text} data-lines={lines} style={lines ? { WebkitLineClamp: lines } : undefined}>
        {`“${children}”`}
      </span>
    </blockquote>
  );
}

export interface ClaimLine {
  /** The fixed word of the claim grammar (IF, AND, THEN); empty for what stands before the first one. */
  word: string;
  text: string;
}

/** A claim in its grammar, one step on each line. The text is the stored one, word for word. */
export function Claim({ lines, size = "normal" }: { lines: readonly ClaimLine[]; size?: "normal" | "large" }) {
  return (
    <p className={css.claim} data-size={size}>
      {lines.map((line, index) => (
        <span key={index} className={css.claimLine} data-first={line.word === "" || undefined}>
          {line.word === "" ? null : <strong className={css.claimWord}>{line.word}</strong>}{" "}
          <span className={css.claimText} dir="auto">
            {line.text}
          </span>{" "}
        </span>
      ))}
    </p>
  );
}

/** A piece of text in which the matches stand between « and »: they get the yellow marker. */
export function Marked({ children, lines, serif = false }: { children: string; lines?: number; serif?: boolean }) {
  return (
    <span
      className={css.text}
      dir="auto"
      data-variant="small"
      data-serif={serif || undefined}
      data-lines={lines}
      style={lines ? { WebkitLineClamp: lines } : undefined}
    >
      {children
        .split(/«([^»]*)»/)
        .map((part, index) => (index % 2 === 1 ? <mark key={index} className={css.mark}>{part}</mark> : part))}
    </span>
  );
}
