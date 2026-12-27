import css from "./balance.module.css";

// The one shape people know the app by: a scale with its middle at 50. A claim nobody has spoken for
// or against stands in the middle; quotes for it push to the right in blue, quotes against it to the
// left in orange. The same scale is drawn small beside every claim and large on its card.

/** The support of a claim as a number and its place on the scale. `null`: no live quote. */
export function Balance({ value, label = "Support" }: { value: number | null; label?: string }) {
  if (value === null) {
    return (
      <span className={css.balance}>
        <span className={css.number}>–</span>
        <span className={css.hidden}>{`${label}: none, no live quote`}</span>
        <span className={css.beam} aria-hidden="true" />
      </span>
    );
  }
  const side = value > 50 ? "for" : value < 50 ? "against" : "even";
  return (
    <span className={css.balance} title={`${label} ${value} of 100`}>
      <span className={css.hidden}>{`${label} `}</span>
      <span className={css.number}>{value}</span>
      <span className={css.beam} aria-hidden="true">
        <span
          className={css.bar}
          data-side={side}
          style={{ insetInlineStart: `${Math.min(50, value)}%`, width: `${Math.abs(value - 50)}%` }}
        />
      </span>
    </span>
  );
}

export interface BalancePart {
  key: string;
  side: "for" | "against";
  weight: number;
  label: string;
}

/** The large scale of a card: every person who counts is one piece, as wide as their weight. */
export function BalanceSheet({ value, parts }: { value: number | null; parts: readonly BalancePart[] }) {
  const sum = (side: BalancePart["side"]) => parts.filter((part) => part.side === side).reduce((all, part) => all + part.weight, 0);
  const most = Math.max(sum("for"), sum("against"), 30);
  const pieces = (side: BalancePart["side"]) =>
    parts
      .filter((part) => part.side === side)
      .map((part) => (
        <span key={part.key} className={css.piece} data-side={side} style={{ width: `${(100 * part.weight) / most}%` }} title={`${part.label}: ${part.weight}`} />
      ));
  return (
    <div className={css.sheet}>
      <div className={css.figure}>
        <span className={css.figureNumber}>{value ?? "–"}</span>
        <span className={css.figureOf}>{value === null ? "no live quote" : "of 100"}</span>
      </div>
      <div className={css.arms} aria-hidden="true">
        <div className={css.arm} data-side="against">
          <span className={css.armTrack}>{pieces("against")}</span>
          <span className={css.armLabel}>{`against ${sum("against")}`}</span>
        </div>
        <div className={css.arm} data-side="for">
          <span className={css.armTrack}>{pieces("for")}</span>
          <span className={css.armLabel}>{`for ${sum("for")}`}</span>
        </div>
      </div>
    </div>
  );
}
