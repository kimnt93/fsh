import { useState } from "react";
import css from "./charts.module.css";

// Small charts in HTML. Each one stands beside its numbers: a table, a row of text, or a line that
// reads out the mark under the pointer; the picture alone is never the only way to a number.

const percent = (part: number, whole: number) => `${whole === 0 ? 0 : (100 * part) / whole}%`;

/** How many cards stand where on the scale of support: orange left of the middle, blue right of it. */
export function SupportHistogram({ label, bins }: { label: string; bins: readonly { from: number; cards: number }[] }) {
  const most = Math.max(...bins.map((bin) => bin.cards), 1);
  return (
    <figure className={css.histogram} aria-label={label}>
      <ol className={css.columns}>
        {bins.map((bin) => (
          <li key={bin.from} className={css.column} data-side={bin.from < 50 ? "against" : "for"}>
            <span className={css.hidden}>{`Support ${bin.from} to ${bin.from + (bin.from === 90 ? 10 : 9)}: ${bin.cards} cards`}</span>
            <span className={css.columnValue} aria-hidden="true">
              {bin.cards === 0 ? "" : bin.cards >= 10_000 ? `${Math.round(bin.cards / 1000)}k` : bin.cards.toLocaleString("en-US")}
            </span>
            <span className={css.columnBar} aria-hidden="true" style={{ height: percent(bin.cards, most * 1.25) }} />
          </li>
        ))}
      </ol>
      <div className={css.scale} aria-hidden="true">
        <span>0</span>
        <span className={css.scaleMiddle}>50</span>
        <span>100</span>
      </div>
      <figcaption className={css.sides} aria-hidden="true">
        <span>← more against</span>
        <span>more for →</span>
      </figcaption>
    </figure>
  );
}

export interface MonthPoint {
  month: string;
  /** The name of the month for people. */
  label: string;
  for: number;
  against: number;
  /** The support at the end of the month; undefined where a thing has none. */
  support?: number | null | undefined;
}

/** Month by month: the support as a line on its scale, and under it the quotes that came in. */
export function MonthChart({ label, points }: { label: string; points: readonly MonthPoint[] }) {
  const [at, setAt] = useState(points.length - 1);
  const shown = points[Math.min(at, points.length - 1)];
  const most = Math.max(...points.flatMap((point) => [point.for, point.against]), 1);
  const hasSupport = points.some((point) => point.support !== undefined);
  const x = (index: number) => ((index + 0.5) * 100) / points.length;
  const line = points
    .map((point, index) => ({ index, value: point.support }))
    .filter((point): point is { index: number; value: number } => typeof point.value === "number");
  // About six names fit under the chart, whatever its width.
  const every = Math.max(1, Math.ceil(points.length / 6));
  if (shown === undefined) {
    return null;
  }
  return (
    <figure className={css.months} aria-label={label} onPointerLeave={() => setAt(points.length - 1)}>
      <figcaption className={css.readout} aria-hidden="true">
        <strong>{shown.label}</strong>
        {hasSupport ? <span>{`support ${shown.support ?? "–"}`}</span> : null}
        <span className={css.keyFor}>{`${shown.for} for`}</span>
        <span className={css.keyAgainst}>{`${shown.against} against`}</span>
      </figcaption>
      <div className={css.plot} aria-hidden="true">
        {hasSupport ? (
          <div className={css.linePlot}>
            <svg viewBox="0 0 100 100" preserveAspectRatio="none" className={css.lineSvg}>
              <line x1="0" x2="100" y1="50" y2="50" className={css.middle} />
              <polyline points={line.map((point) => `${x(point.index)},${100 - point.value}`).join(" ")} className={css.line} />
            </svg>
            {line
              .filter((point) => point.index === at || point.index === line.at(-1)?.index)
              .map((point) => (
                <span key={point.index} className={css.dot} style={{ insetInlineStart: `${x(point.index)}%`, insetBlockEnd: `${point.value}%` }} />
              ))}
            <span className={css.axisTop}>100</span>
            <span className={css.axisMiddle}>50</span>
            <span className={css.axisBottom}>0</span>
          </div>
        ) : null}
        <div className={css.barPlot}>
          {points.map((point) => (
            <span key={point.month} className={css.monthColumn}>
              <span className={css.half}>
                <span className={css.barFor} style={{ height: percent(point.for, most) }} />
              </span>
              <span className={css.half}>
                <span className={css.barAgainst} style={{ height: percent(point.against, most) }} />
              </span>
            </span>
          ))}
        </div>
        <div className={css.hits}>
          {points.map((point, index) => (
            <span key={point.month} className={css.hit} data-on={index === at || undefined} onPointerEnter={() => setAt(index)} />
          ))}
        </div>
      </div>
      <div className={css.monthNames} aria-hidden="true">
        {points.map((point, index) => (
          <span key={point.month} className={css.monthName} data-end={index > points.length * 0.8 || undefined}>
            {index % every === 0 ? point.label : ""}
          </span>
        ))}
      </div>
    </figure>
  );
}

export interface IntervalPoint {
  key: string;
  label: string;
  value: number;
  low: number;
  high: number;
  /** The numbers behind it, in words. */
  detail: string;
}

/** Shares with their 95 % range against a line that they must not fall below. */
export function Intervals({ label, points, line, from }: { label: string; points: readonly IntervalPoint[]; line: number; from: number }) {
  const at = (value: number) => `${(100 * (Math.max(value, from) - from)) / (100 - from)}%`;
  return (
    <div className={css.intervals}>
      <ul className={css.intervalRows} aria-label={label}>
        {points.map((point) => (
          <li key={point.key} className={css.intervalRow}>
            <span className={css.intervalLabel}>{point.label}</span>
            <span className={css.track} aria-hidden="true">
              <span className={css.mustLine} style={{ insetInlineStart: at(line) }} />
              <span className={css.range} style={{ insetInlineStart: at(point.low), width: `calc(${at(point.high)} - ${at(point.low)})` }} />
              <span className={css.point} data-low={point.high < line || undefined} style={{ insetInlineStart: at(point.value) }} />
            </span>
            <span className={css.intervalValue}>
              <strong>{`${Math.round(point.value)} %`}</strong> <span className={css.quiet}>{point.detail}</span>
            </span>
          </li>
        ))}
      </ul>
      <div className={css.intervalRow} aria-hidden="true">
        <span />
        <span className={css.trackScale}>
          <span>{`${from} %`}</span>
          <span className={css.lineName} style={{ insetInlineStart: at(line) }}>{`${line} %`}</span>
          <span>100 %</span>
        </span>
        <span />
      </div>
    </div>
  );
}

/** A few amounts under each other, each with its bar. */
export function WeekBars({ label, items }: { label: string; items: readonly { key: string; label: string; value: number; text: string }[] }) {
  const most = Math.max(...items.map((item) => item.value), 1);
  return (
    <ul className={css.weeks} aria-label={label}>
      {items.map((item) => (
        <li key={item.key} className={css.week}>
          <span>{item.label}</span>
          <span className={css.weekTrack} aria-hidden="true">
            <span className={css.weekBar} style={{ width: percent(item.value, most) }} />
          </span>
          <span className={css.weekValue}>{item.text}</span>
        </li>
      ))}
    </ul>
  );
}

/** How much of a daily allowance is used. The words say it; the bar repeats it. */
export function Meter({ used, limit, unit }: { used: number; limit: number; unit: string }) {
  return (
    <span className={css.meter}>
      <span className={css.meterText}>{`${used} of ${limit} ${unit}`}</span>
      <span className={css.meterTrack} aria-hidden="true">
        <span className={css.meterBar} style={{ width: percent(Math.min(used, limit), limit) }} />
      </span>
    </span>
  );
}
