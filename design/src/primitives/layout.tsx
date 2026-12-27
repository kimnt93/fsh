import { useEffect, useRef, useState, type ReactNode } from "react";
import css from "./layout.module.css";
import { Anchor } from "./navigation";

export type Space = 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7;

export interface FrameItem {
  to: string;
  label: string;
  /** How much waits for the owner there. */
  waiting?: number | undefined;
}

export interface FrameProps {
  items: readonly FrameItem[];
  /** The `to` of the item that is open. */
  current: string | null;
  /** The search field above a screen that has none of its own. */
  search?: ReactNode;
  /** Below the navigation: the theme, the helper process. */
  foot?: ReactNode;
  /** A line about the whole app, above the screen. */
  strip?: ReactNode;
  children: ReactNode;
}

/** The page around every screen: a rail beside it on a desktop, a bar above it on a tablet, a menu on a phone. */
export function Frame({ items, current, search, foot, strip, children }: FrameProps) {
  const [open, setOpen] = useState(false);
  return (
    <div className={css.frame}>
      <a className={css.skip} href="#content">
        Skip to the content
      </a>
      <header className={css.rail} data-open={open || undefined}>
        <div className={css.brandRow}>
          <Anchor to="/" className={css.brand} aria-label="fsh, overview">
            <span className={css.brandBeam} aria-hidden="true" />
            fsh
          </Anchor>
          <button type="button" className={css.menu} aria-expanded={open} aria-controls="navigation" onClick={() => setOpen(!open)}>
            {open ? "Close" : "Menu"}
          </button>
        </div>
        <div id="navigation" className={css.navigation}>
          <nav aria-label="Screens">
            <ul className={css.items}>
              {items.map((item) => (
                <li key={item.to}>
                  <Anchor to={item.to} className={css.item} aria-current={item.to === current ? "page" : undefined}>
                    {item.label}
                    {item.waiting ? (
                      <span className={css.waiting}>
                        {item.waiting.toLocaleString("en-US")}
                        <span className={css.hidden}> waiting for you</span>
                      </span>
                    ) : null}
                  </Anchor>
                </li>
              ))}
            </ul>
          </nav>
          {foot ? <div className={css.foot}>{foot}</div> : null}
        </div>
      </header>
      <div className={css.page} id="content" tabIndex={-1}>
        {strip}
        {search ? <div className={css.search}>{search}</div> : null}
        {children}
        {foot ? <div className={css.pageFoot}>{foot}</div> : null}
      </div>
    </div>
  );
}

export interface ScreenProps {
  title: string;
  /** The way back, above the title. */
  back?: { label: string; to: string } | undefined;
  /** What the title names, above it: "Rule about trade management". */
  kicker?: string | undefined;
  /** One sentence under the title. */
  lead?: string | undefined;
  /** Beside the title: a number, a state, the screen's actions. */
  aside?: ReactNode;
  /** A screen whose first element is its own heading (search) hides the title from the eye. */
  quietTitle?: boolean;
  children: ReactNode;
}

/** One screen: its title (the page's only h1 and the document title), the way back, the content. */
export function Screen({ title, back, kicker, lead, aside, quietTitle = false, children }: ScreenProps) {
  useEffect(() => {
    document.title = `${title} · fsh`;
  }, [title]);
  return (
    <main className={css.screen}>
      {back ? (
        <Anchor to={back.to} className={css.back}>
          <span aria-hidden="true">← </span>
          {back.label}
        </Anchor>
      ) : null}
      <div className={quietTitle ? css.hidden : css.titleRow}>
        <div className={css.titles}>
          {kicker ? <span className={css.kicker}>{kicker}</span> : null}
          <h1 className={css.title} dir="auto">
            {title}
          </h1>
          {lead ? <span className={css.lead}>{lead}</span> : null}
        </div>
        {aside ? <div className={css.aside}>{aside}</div> : null}
      </div>
      <div className={css.body}>{children}</div>
    </main>
  );
}

export interface SectionProps {
  title: string;
  /** What the section answers, in a few words beside the title. */
  note?: string | undefined;
  aside?: ReactNode;
  /** What the section is about; when that changes, the title takes the focus, so that a keyboard or a
   * screen reader goes on with the new content and not from the top of the page. */
  focusOn?: string | number | undefined;
  /** The title takes the focus when the section appears: it answers what was just pressed. */
  startFocused?: boolean;
  children: ReactNode;
}

/** A part of a screen under an ink rule, like a ledger: no box around it. */
export function Section({ title, note, aside, focusOn, startFocused = false, children }: SectionProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  const last = useRef(startFocused ? null : focusOn);
  useEffect(() => {
    if (last.current !== focusOn) {
      last.current = focusOn;
      heading.current?.focus();
    }
  }, [focusOn]);
  return (
    <section className={css.section}>
      <div className={css.sectionHead}>
        <h2 ref={heading} tabIndex={focusOn === undefined ? undefined : -1} className={css.sectionTitle}>{title}</h2>
        {note ? <span className={css.sectionNote}>{note}</span> : null}
        {aside ? <div className={css.sectionAside}>{aside}</div> : null}
      </div>
      {children}
    </section>
  );
}

export interface StackProps {
  gap?: Space;
  direction?: "column" | "row";
  align?: "start" | "center" | "end" | "stretch" | "baseline";
  justify?: "start" | "between" | "end";
  wrap?: boolean;
  children: ReactNode;
}

const flex = { start: "flex-start", center: "center", end: "flex-end", stretch: "stretch", between: "space-between", baseline: "baseline" };

/** Flex layout: a column by default. */
export function Stack(props: StackProps) {
  const { gap = 3, direction = "column", align = "stretch", justify = "start", wrap = false, children } = props;
  return (
    <div
      className={css.stack}
      style={{
        gap: `var(--space-${gap})`,
        flexDirection: direction,
        alignItems: flex[align],
        justifyContent: flex[justify],
        flexWrap: wrap ? "wrap" : "nowrap",
      }}
    >
      {children}
    </div>
  );
}

export interface ColumnsProps {
  /** What stands on the left and is read before the side, also where all is one column. */
  first?: ReactNode;
  main: ReactNode;
  side: ReactNode;
  share?: "wide" | "even";
}

/** Two columns where there is room; below each other in the order first, side, main, or main, side. */
export function Columns({ first, main, side, share = "wide" }: ColumnsProps) {
  if (first !== undefined) {
    return (
      <div className={css.columns}>
        <div className={css.columnsInner} data-first>
          <div className={css.columnFirst}>{first}</div>
          <div className={css.columnSide}>{side}</div>
          <div className={css.column}>{main}</div>
        </div>
      </div>
    );
  }
  return (
    <div className={css.columns}>
      <div className={css.columnsInner} data-share={share}>
        <div className={css.column}>{main}</div>
        <div className={css.column}>{side}</div>
      </div>
    </div>
  );
}

/** Equal cells, as many beside each other as fit. */
export function Grid({ min = "normal", children }: { min?: "narrow" | "normal" | "wide"; children: ReactNode }) {
  return (
    <div className={css.grid} data-min={min}>
      {children}
    </div>
  );
}

/** A list with what is open in it: beside each other on a desktop, one at a time below. */
export function Split({ list, detail, showing }: { list: ReactNode; detail: ReactNode; showing: "list" | "detail" }) {
  return (
    <div className={css.split} data-showing={showing}>
      <div className={css.splitList}>{list}</div>
      <div className={css.splitDetail}>{detail}</div>
    </div>
  );
}

/** A quiet surface for one thing among others: a side of a contradiction, a selected node. */
export function Tint({ tone = "plain", children }: { tone?: "plain" | "for" | "against" | "mark"; children: ReactNode }) {
  return (
    <div className={css.tint} data-tone={tone}>
      {children}
    </div>
  );
}
