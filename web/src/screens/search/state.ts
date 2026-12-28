import type { CardKind, Category, EvidenceLevel, HitType, SearchQuery, SearchResult } from "../../contract/fsh";
import type { Problem } from "../load";

// The search screen as one state. The old answer stays on the screen until the new one is there.

export interface Filters {
  type: HitType | "all";
  kind: CardKind | "";
  category: Category | "";
  evidence: EvidenceLevel | "";
  /** At least so many people. */
  persons: "" | "2" | "3";
}

export interface Answered {
  result: SearchResult;
  elapsed: number;
}

export interface SearchState {
  text: string;
  filters: Filters;
  /** How many hits are asked for; grows with "Show more". */
  limit: number;
  answer: Answered | null;
  busy: "no" | "yes" | "slow";
  problem: Problem | null;
  attempt: number;
}

export const PAGE = 20;
export const noFilters: Filters = { type: "all", kind: "", category: "", evidence: "", persons: "" };

export const startSearch = (text = "", filters: Partial<Filters> = {}): SearchState => ({
  text,
  filters: { ...noFilters, ...filters },
  limit: PAGE,
  answer: null,
  busy: "no",
  problem: null,
  attempt: 0,
});

export type SearchEvent =
  | { type: "typed"; text: string }
  | { type: "filtered"; filters: Partial<Filters> }
  | { type: "more" }
  | { type: "again" }
  | { type: "asked" }
  | { type: "slow" }
  | { type: "answered"; answer: Answered }
  | { type: "failed"; problem: Problem };

export function searchReducer(state: SearchState, event: SearchEvent): SearchState {
  switch (event.type) {
    case "typed":
      // An empty field is the start again, not a search for nothing.
      return event.text.trim() === ""
        ? { ...startSearch("", state.filters), text: event.text }
        : { ...state, text: event.text, limit: PAGE, problem: null };
    case "filtered":
      return { ...state, filters: { ...state.filters, ...event.filters }, limit: PAGE, problem: null };
    case "more":
      return { ...state, limit: state.limit + PAGE };
    case "again":
      return { ...state, problem: null, attempt: state.attempt + 1 };
    case "asked":
      return { ...state, busy: "yes" };
    case "slow":
      return state.busy === "yes" ? { ...state, busy: "slow" } : state;
    case "answered":
      return { ...state, answer: event.answer, busy: "no", problem: null };
    case "failed":
      return { ...state, busy: "no", problem: event.problem };
  }
}

export function queryOf({ text, filters, limit }: Pick<SearchState, "text" | "filters" | "limit">): SearchQuery {
  return {
    text: text.trim(),
    types: filters.type === "all" ? [] : [filters.type],
    limit,
    ...(filters.kind === "" ? {} : { kind: filters.kind }),
    ...(filters.category === "" ? {} : { category: filters.category }),
    ...(filters.evidence === "" ? {} : { evidence_min: filters.evidence }),
    ...(filters.persons === "" ? {} : { min_persons: Number(filters.persons) }),
  };
}

/** The filters that are on, without the type. */
export const filtersOn = (filters: Filters) => [filters.kind, filters.category, filters.evidence, filters.persons].filter((value) => value !== "").length;

const NAMES = ["type", "kind", "category", "evidence", "persons"] as const;

/** A search as an address, so that Back from a card finds it again. */
export function searchAddress(text: string, filters: Filters): string {
  const query = new URLSearchParams(text.trim() === "" ? {} : { q: text.trim() });
  for (const name of NAMES) {
    if (filters[name] !== noFilters[name]) {
      query.set(name, filters[name]);
    }
  }
  const all = query.toString();
  return all === "" ? "/search" : `/search?${all}`;
}

export function readSearch(address: string): SearchState {
  const query = new URLSearchParams(address);
  const filters = Object.fromEntries(NAMES.flatMap((name) => (query.has(name) ? [[name, query.get(name)]] : []))) as Partial<Filters>;
  return startSearch(query.get("q") ?? "", filters);
}
