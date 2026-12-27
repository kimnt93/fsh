import type { ReactNode } from "react";
import css from "./data.module.css";
import { Anchor } from "./navigation";

/** Pairs of a name and what it is. */
export function Facts({ items }: { items: readonly { label: string; value: ReactNode }[] }) {
  return (
    <dl className={css.facts}>
      {items.map((item) => (
        <div key={item.label} className={css.fact}>
          <dt className={css.factLabel}>{item.label}</dt>
          <dd className={css.factValue}>{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** A list with a name. */
export function List({ label, ordered = false, children }: { label: string; ordered?: boolean; children: ReactNode }) {
  const Tag = ordered ? "ol" : "ul";
  return (
    <Tag className={css.list} aria-label={label}>
      {children}
    </Tag>
  );
}

export interface ListRowProps {
  title: ReactNode;
  children?: ReactNode;
  trailing?: ReactNode;
  /** The whole row leads there; its name for screen readers is the title. */
  to?: string | undefined;
  current?: boolean;
}

/** One line of a list. With `to` a click anywhere on it opens the place; the title is the link. */
export function ListRow({ title, children, trailing, to, current = false }: ListRowProps) {
  return (
    <li className={css.row} data-link={to === undefined ? undefined : true} data-current={current || undefined}>
      <div className={css.rowMain}>
        {to === undefined ? (
          <span className={css.rowTitle} dir="auto">
            {title}
          </span>
        ) : (
          <Anchor to={to} className={css.rowLink} dir="auto" aria-current={current ? "true" : undefined}>
            {title}
          </Anchor>
        )}
        {children}
      </div>
      {trailing ? <div className={css.rowTrailing}>{trailing}</div> : null}
    </li>
  );
}

export interface TableRow {
  id: string;
  cells: readonly ReactNode[];
}

/** A table (`tight`: a short column that stays on one line); where it is narrow, each row becomes a block with its column names, without the cells that are `null`. */
export function Table({ label, columns, rows }: { label: string; columns: readonly { label: string; number?: boolean; tight?: boolean }[]; rows: readonly TableRow[] }) {
  return (
    <div className={css.tableBox} data-wide={(columns.length > 4 && columns.filter((column) => !column.number).length > 3) || undefined}>
      <table className={css.table} role="table" aria-label={label}>
        <thead className={css.head}>
          <tr role="row">
            {columns.map((column) => (
              <th key={column.label} scope="col" role="columnheader" data-number={column.number || undefined}>
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} className={css.tableRow} role="row">
              {row.cells.map((cell, index) => (
                <td key={columns[index]?.label ?? index} data-label={columns[index]?.label} data-number={columns[index]?.number || undefined} data-tight={columns[index]?.tight || undefined} data-none={cell === null || undefined}>
                  <div className={css.cell}>{cell ?? "–"}</div>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
