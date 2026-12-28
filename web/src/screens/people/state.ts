import type { GraphEdge, PersonRow, PersonRowGap } from "../../contract/fsh";

export type Row = PersonRow & PersonRowGap;

export interface Other {
  id: string;
  name: string;
  /** On how many cards the two say the same, and the opposite. */
  agrees: number;
  disagrees: number;
}

/** Who a person agrees and disagrees with, those who disagree first, from the edges around them. */
export function others(id: string, edges: readonly GraphEdge[], names: ReadonlyMap<string, string>): Other[] {
  const me = `person:${id}`;
  const found = new Map<string, Other>();
  for (const { a, b, kind, n } of edges) {
    if ((kind === "agrees" || kind === "disagrees") && (a === me || b === me)) {
      const node = a === me ? b : a;
      const other = found.get(node) ?? { id: node.slice("person:".length), name: names.get(node) ?? node, agrees: 0, disagrees: 0 };
      found.set(node, { ...other, [kind]: other[kind] + n });
    }
  }
  return [...found.values()].sort((a, b) => b.disagrees - a.disagrees || b.agrees - a.agrees || a.name.localeCompare(b.name));
}

/** The people whose name, work or firm holds the words; accents and capitals do not matter. */
export function filterPeople(rows: readonly Row[], text: string): Row[] {
  const bare = (value: string) => value.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  const wanted = bare(text).split(/\s+/).filter(Boolean);
  return rows.filter((row) => {
    const all = bare(`${row.canonical_name} ${row.profession.replaceAll("_", " ")} ${row.affiliation ?? ""}`);
    return wanted.every((word) => all.includes(word));
  });
}

/** Those the owner has to judge first, then the ones with the most cards. */
export const byWeight = (rows: readonly Row[]): Row[] =>
  [...rows].sort((a, b) => b.questions - a.questions || b.cards - a.cards || a.canonical_name.localeCompare(b.canonical_name));
