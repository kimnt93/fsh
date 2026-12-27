// The addresses of the dashboard. A screen links with these; the app shell turns them into routes.

export type ReviewTab = "people" | "contradictions" | "samples";

export const paths = {
  overview: "/",
  search: (text = "") => (text === "" ? "/search" : `/search?q=${encodeURIComponent(text)}`),
  card: (id: number) => `/card/${id}`,
  people: "/people",
  person: (id: string) => `/people/${encodeURIComponent(id)}`,
  graph: (node = "") => (node === "" ? "/graph" : `/graph/${encodeURIComponent(node)}`),
  sources: "/sources",
  review: (tab: ReviewTab = "people", id?: number) => `/review/${tab}${id === undefined ? "" : `/${id}`}`,
  settled: "/review/settled",
  improvement: "/improvement",
} as const;
