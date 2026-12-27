import type { GraphEdge, PersonRow, PersonRowGap } from "../../contract/fsh";

export type Row = PersonRow & PersonRowGap;

/** Who a person agrees and disagrees with, the most first, from the edges around them. */
export function others(id: string, edges: readonly GraphEdge[], names: ReadonlyMap<string, string>) {
  const me = `person:${id}`;
  return edges
    .filter((edge) => (edge.kind === "agrees" || edge.kind === "disagrees") && (edge.a === me || edge.b === me))
    .map((edge) => {
      const other = edge.a === me ? edge.b : edge.a;
      return { id: other.slice("person:".length), name: names.get(other) ?? other, kind: edge.kind as "agrees" | "disagrees", n: edge.n };
    })
    .sort((a, b) => Number(a.kind === "agrees") - Number(b.kind === "agrees") || b.n - a.n || a.name.localeCompare(b.name));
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
