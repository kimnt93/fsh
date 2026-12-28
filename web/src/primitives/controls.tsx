import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import css from "./controls.module.css";
import { Anchor } from "./navigation";
import { Text } from "./text";

export interface ButtonProps {
  label: string;
  onPress: () => void;
  variant?: "primary" | "secondary" | "ghost";
  /** As high as the large search field, to stand beside it. */
  size?: "normal" | "large";
  disabled?: boolean;
  /** What it is about, for whoever hears it apart from its row. */
  about?: string;
}

export function Button({ label, onPress, variant = "primary", size = "normal", disabled = false, about }: ButtonProps) {
  return (
    <button type="button" className={css.button} data-variant={variant} data-size={size} disabled={disabled} aria-label={about && `${label}: ${about}`} onClick={onPress}>
      {label}
    </button>
  );
}

/** An address that a link may lead to: http or https, whatever else the text of a stranger says. */
export function webAddress(source: string | null | undefined): string | null {
  const url = source && URL.canParse(source) ? new URL(source) : null;
  return url && (url.protocol === "https:" || url.protocol === "http:") ? url.href : null;
}

/** A link: to a place in the app (`to`), or to the source of a quote (`source`, opens a new tab). A source that is no web address is plain text. */
export function TextLink(props: { label: string; weight?: "regular" | "bold"; quiet?: boolean } & ({ to: string } | { source: string | null })) {
  const look = { className: css.link, "data-weight": props.weight ?? "regular", "data-quiet": props.quiet || undefined, dir: "auto" };
  if ("to" in props) {
    return (
      <Anchor {...look} to={props.to}>
        {props.label}
      </Anchor>
    );
  }
  const address = webAddress(props.source);
  if (address === null) {
    return <Text weight={props.weight ?? "regular"}>{props.label}</Text>;
  }
  return (
    <a {...look} href={address} target="_blank" rel="noreferrer noopener">
      {props.label}
      <span aria-hidden="true">{"\u00a0↗"}</span>
      <span className={css.hidden}> (opens the source in a new tab)</span>
    </a>
  );
}

export interface Option<T extends string> {
  value: T;
  label: string;
  /** How many are behind this option. */
  count?: number | undefined;
  /** The count waits for the owner: it gets the marker. */
  waits?: boolean;
}

/** One of a few: always exactly one is on. */
export function Choice<T extends string>({ label, options, value, onChange }: { label: string; options: readonly Option<T>[]; value: T; onChange: (value: T) => void }) {
  return (
    <div className={css.choice} role="group" aria-label={label}>
      {options.map((option) => (
        <button key={option.value} type="button" className={css.choiceItem} aria-pressed={option.value === value} onClick={() => onChange(option.value)}>
          {option.label}
          {option.count === undefined ? null : (
            <span className={css.count} data-waits={option.waits && option.count > 0 ? true : undefined}>
              {option.count.toLocaleString("en-US")}
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

/** Any of a few, each on or off by itself. */
export function ToggleGroup<T extends string>({ label, options, on, onToggle }: { label: string; options: readonly Option<T>[]; on: readonly T[]; onToggle: (value: T) => void }) {
  return (
    <div className={css.toggles} role="group" aria-label={label}>
      {options.map((option) => (
        <button key={option.value} type="button" className={css.toggle} aria-pressed={on.includes(option.value)} onClick={() => onToggle(option.value)}>
          {option.label}
          {option.count === undefined ? null : <span className={css.count}>{option.count.toLocaleString("en-US")}</span>}
        </button>
      ))}
    </div>
  );
}

export interface SearchFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  onEnter?: () => void;
  placeholder?: string;
  size?: "normal" | "large";
  /** Take the focus when the screen opens: only on the screen that is there to search. */
  start?: boolean;
  /** `/` jumps into the field from anywhere on the screen. */
  slash?: boolean;
}

export function SearchField({ label, value, onChange, onEnter, placeholder, size = "normal", start = false, slash = false }: SearchFieldProps) {
  const input = useRef<HTMLInputElement>(null);
  const id = useId();
  useEffect(() => {
    if (start) {
      input.current?.focus();
    }
  }, [start]);
  useEffect(() => {
    if (!slash) {
      return undefined;
    }
    const jump = (event: KeyboardEvent) => {
      const typing = event.target instanceof HTMLElement && event.target.closest("input, textarea, select");
      if (event.key === "/" && !typing) {
        event.preventDefault();
        input.current?.focus();
      }
    };
    document.addEventListener("keydown", jump);
    return () => document.removeEventListener("keydown", jump);
  }, [slash]);
  return (
    <form
      role="search"
      className={css.search}
      data-size={size}
      onSubmit={(event) => {
        event.preventDefault();
        onEnter?.();
      }}
    >
      <label htmlFor={id} className={size === "large" ? css.searchLabel : css.hidden}>
        {label}
      </label>
      <input
        ref={input}
        id={id}
        type="search"
        className={css.input}
        value={value}
        placeholder={placeholder}
        autoComplete="off"
        spellCheck={false}
        onChange={(event) => onChange(event.target.value)}
      />
    </form>
  );
}

export function SelectField<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: readonly Option<T>[]; onChange: (value: T) => void }) {
  const id = useId();
  return (
    <div className={css.field}>
      <label htmlFor={id} className={css.fieldLabel}>
        {label}
      </label>
      <select id={id} className={css.input} value={value} onChange={(event) => onChange(event.target.value as T)}>
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}

export function DateField({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  const id = useId();
  return (
    <div className={css.field}>
      <label htmlFor={id} className={css.fieldLabel}>
        {label}
      </label>
      <input id={id} type="date" className={css.input} value={value} onChange={(event) => onChange(event.target.value)} />
    </div>
  );
}

export function TextArea({ label, hint, value, onChange }: { label: string; hint?: string; value: string; onChange: (value: string) => void }) {
  const id = useId();
  return (
    <div className={css.field}>
      <label htmlFor={id} className={css.fieldLabel}>
        {label}
      </label>
      <textarea id={id} className={css.input} rows={2} value={value} aria-describedby={hint ? `${id}-hint` : undefined} onChange={(event) => onChange(event.target.value)} />
      {hint ? (
        <span id={`${id}-hint`} className={css.hint}>
          {hint}
        </span>
      ) : null}
    </div>
  );
}

/** A command for the owner to type in a terminal. The screen can copy it, never run it. */
export function Command({ children, note }: { children: string; note?: string }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    navigator.clipboard?.writeText(children).then(
      () => setCopied(true),
      () => setCopied(false),
    );
  };
  return (
    <span className={css.command}>
      {note ? <span className={css.commandNote}>{note}</span> : null}
      <span className={css.commandLine}>
        <code className={css.code}>{children}</code>
        <button type="button" className={css.copy} onClick={copy} aria-label={`Copy the command ${children}`}>
          {copied ? "Copied" : "Copy"}
        </button>
      </span>
    </span>
  );
}

/** More of the same, closed at first. */
export function Disclosure({ label, open = false, children }: { label: string; open?: boolean; children: ReactNode }) {
  return (
    <details className={css.details} open={open}>
      <summary className={css.summary}>{label}</summary>
      <div className={css.detailsBody}>{children}</div>
    </details>
  );
}
