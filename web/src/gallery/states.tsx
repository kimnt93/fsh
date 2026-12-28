import type { ReactElement } from "react";
import type { HelperStatus, ReviewQueue, SearchQuery } from "../contract/fsh";
import { broken } from "../mocks/scenarios";
import { emptyWorld, largeWorld, readyWorld } from "../mocks/sets";
import { createStore, type Store, type World } from "../mocks/store";
import { address, TODAY } from "../mocks/world";
import { CommandError } from "../contract/fsh";
import { QUOTES } from "../screens/card/Card";
import { CardView, type CardProps } from "../screens/card/CardView";
import { GraphStartView, GraphView, startControls, type GraphControls } from "../screens/graph/GraphView";
import { LIMIT } from "../screens/graph/state";
import { ImprovementView } from "../screens/improvement/ImprovementView";
import { loadReducer, loading, problemOf, type Load } from "../screens/load";
import { OverviewView, type OverviewData } from "../screens/overview/OverviewView";
import { ROWS } from "../screens/people/People";
import { PeopleView, type PeopleProps, type PersonData } from "../screens/people/PeopleView";
import { ReviewView } from "../screens/review/ReviewView";
import { reviewReducer, startReview, type ReviewEvent, type ReviewState, type Tab } from "../screens/review/state";
import { SearchView } from "../screens/search/SearchView";
import { queryOf, searchReducer, startSearch, type SearchEvent, type SearchState } from "../screens/search/state";
import { Locked } from "../screens/shell/Locked";
import { ShellView, type ScreenName } from "../screens/shell/ShellView";
import { SourcesView } from "../screens/sources/SourcesView";

// Every state of design.json, drawn from the mock store by the screens' own reducers. A state that
// cannot be reached by events cannot be drawn here either.

export interface GalleryEntry {
  render: () => ReactElement;
  /** Where the clickable prototype shows the same, or how it gets there. */
  prototype: string;
}

const nothing = () => undefined;

const lazy = <T,>(make: () => T) => {
  let made: { value: T } | undefined;
  return () => (made ??= { value: make() }).value;
};
const ready = lazy(() => createStore(readyWorld()));
const empty = lazy(() => createStore(emptyWorld()));
const large = lazy(() => createStore(largeWorld()));
/** The normal store without the quotes of one card: what is left when all were taken back. */
const suspended = lazy(() => {
  const world: World = readyWorld();
  return createStore({
    ...world,
    contradictions: [],
    cards: world.cards.map((card) =>
      card.id === 45 ? { ...card, quotes: card.quotes.map((quote) => ({ ...quote, takenBack: { at: "2026-11-12", reason: "the talk was satire" } })) } : card,
    ),
  });
});

const loaded = <T,>(data: T): Load<T> => loadReducer<T>(loading, { type: "loaded", data });
const failed = <T,>(error: Error = broken()): Load<T> => loadReducer<T>(loading, { type: "failed", problem: problemOf(error) });
const slow: Load<never> = loadReducer<never>(loading, { type: "slow" });

const RUNNING: HelperStatus = { running: true, up_sec: 1260, answered: 342, memory_mb: 214 };
const OFF: HelperStatus = { running: false, why: "FSH_NO_DAEMON=1 is set" };

function inShell(screen: ScreenName, view: ReactElement, options: { store?: () => Store; helper?: HelperStatus; byProgram?: boolean } = {}) {
  const { for_the_owner: waiting } = (options.store ?? ready)().waiting();
  return (
    <ShellView
      screen={screen}
      helper={options.helper ?? RUNNING}
      byProgram={options.byProgram ?? false}
      waiting={waiting.person + waiting.contradiction + waiting.sample}
      theme="system"
      onTheme={nothing}
      searchText=""
      onSearchText={nothing}
      onSearch={nothing}
    >
      {view}
    </ShellView>
  );
}

type States = Record<string, GalleryEntry>;

/** The states that look alike on every screen: on the way, slow, failed, and without the helper process. */
function common(screen: ScreenName, path: string, draw: (load: Load<never> | null) => ReactElement): States {
  return {
    loading: { render: () => inShell(screen, draw(loading)), prototype: `${path}?scenario=loading` },
    error: { render: () => inShell(screen, draw(failed())), prototype: `${path}?scenario=error` },
    slow: { render: () => inShell(screen, draw(slow)), prototype: `${path}?scenario=slow` },
    "helper-off": { render: () => inShell(screen, draw(null), { helper: OFF }), prototype: `${path}?scenario=helper-off` },
  };
}

// --- overview ---------------------------------------------------------------------------------------------

function overviewData(store: Store): OverviewData {
  return {
    stats: store.stats(),
    runs: store.runs().runs,
    gaps: store.gaps().gaps,
    sites: store.sites(),
    improve: store.improve(),
    waiting: store.waiting(),
  };
}
function estimated(store: Store): OverviewData {
  const data = overviewData(store);
  return { ...data, stats: { ...data.stats, support_estimate: { looked_at: 2000, of: data.stats.tables["knowledge_cards"] ?? 0 } } };
}
const overview = (load: Load<OverviewData>) => <OverviewView load={load} onRetry={nothing} text="" onText={nothing} onSearch={nothing} />;

// --- search -----------------------------------------------------------------------------------------------

const searched = (store: Store, query: SearchQuery, elapsed = 60): SearchEvent => ({ type: "answered", answer: { result: store.search(query), elapsed } });
const after = (state: SearchState, ...events: SearchEvent[]) => events.reduce(searchReducer, state);

/** The state after typing this and waiting for the answer. */
function answered(store: Store, text: string, filters: Partial<SearchState["filters"]> = {}, elapsed?: number): SearchState {
  const typed = after(startSearch("", filters), { type: "typed", text }, { type: "asked" });
  return after(typed, searched(store, queryOf(typed), elapsed));
}
const typedOnly = (...events: SearchEvent[]) => after(startSearch(), { type: "typed", text: "sell a breakout" }, { type: "asked" }, ...events);
const search = (state: SearchState, options: Parameters<typeof inShell>[2] = {}) =>
  inShell("search", <SearchView state={state} helperRuns={options.helper?.running ?? true} dispatch={nothing} />, options);

// --- card -------------------------------------------------------------------------------------------------

const cardData = (store: Store, id: number) => loaded({ card: store.card(id), timeline: store.timeline(`card:${id}`), contradictions: store.contradictions(id) });
const card = (id: number, load: CardProps["load"], quotes = QUOTES) => (
  <CardView id={id} load={load} onRetry={nothing} back="/search?q=sell%20a%20breakout" quotes={quotes} onMoreQuotes={nothing} />
);

// --- people ----------------------------------------------------------------------------------------------

function personData(store: Store, id: string): PersonData {
  return {
    person: store.person(id),
    cards: store.personCards(id),
    rulebooks: store.rulebook(id).skills,
    around: store.graph({ node: `person:${id}`, depth: 1, limit: LIMIT }),
    timeline: store.timeline(`person:${id}`),
    questions: store.questionsAbout(id),
  };
}
const ILSE = "ilse-verhoorn";
const people = (props: Partial<PeopleProps>, store = ready) => (
  <PeopleView
    people={loaded(store().people().persons)}
    onRetryPeople={nothing}
    filter=""
    onFilter={nothing}
    shown={ROWS}
    onMore={nothing}
    id={null}
    person={loading}
    onRetryPerson={nothing}
    {...props}
  />
);

// --- graph ------------------------------------------------------------------------------------------------

const graphOf = (store: Store, node: string, depth: 1 | 2) => loaded(store.graph({ node, depth, limit: LIMIT }));
const graph = (node: string, load: Parameters<typeof GraphView>[0]["load"], controls: Partial<GraphControls> = {}) => (
  <GraphView node={node} load={load} onRetry={nothing} controls={{ ...startControls, ...controls }} onControls={nothing} onOpen={nothing} />
);
const START = "card:40";

// --- review -----------------------------------------------------------------------------------------------

function judged(store: Store, tab: Tab, ...events: ReviewEvent[]): Load<ReviewState> {
  return judgedIn(store.reviews(), tab, ...events);
}
const judgedIn = (queue: ReviewQueue, tab: Tab, ...events: ReviewEvent[]) => loaded(events.reduce(reviewReducer, startReview(queue, tab)));
const same: ReviewEvent = { type: "answered", as: "same", seconds: 34 };
const apart: ReviewEvent = {
  type: "sent",
  decision: { type: "contradiction", id: 7, mark: "000000000007", as: "explained", reason: "They speak of two moments.", when_a: "the stock is far above its average", when_b: "it hasn't left its base yet" },
};
const first = (queue: ReviewQueue) => queue.persons.slice(0, 1);
/** As many answers as one command takes. */
const fullList = (): ReviewQueue => {
  const queue = ready().reviews();
  const persons = first(queue).flatMap((question) =>
    Array.from({ length: 20 }, (_, at) => {
      const id = question.id + at;
      return { question: { ...question, id, mention: { ...question.mention, name: `${question.mention.name} ${at + 1}` } }, decision: { type: "person" as const, id, mark: question.mark ?? "", as: "same" as const, person: "ilse-verhoorn", seconds: 5 + at } };
    }),
  );
  return { ...queue, held: { ...queue.held, persons } };
};
const changed = (): ReviewQueue => ({ ...ready().reviews(), dropped: [{ about: { type: "person", id: 112 }, why: "changed" }, { about: { type: "person", id: 101 }, why: "settled" }] });
/** A question about a page: one that nothing but a word of an agent ties to the person. */
const aboutPage = (): ReviewQueue => {
  const queue = ready().reviews();
  const page = first(queue).map((row) => ({
    ...row,
    about: "link" as const,
    mention: { platform: "x", handle: "i_verhoorn" },
    page: address("verhoorn"),
    passage: null,
    examples: [],
    texts: 0,
    candidates: row.candidates.map(({ points, ...one }) => ({ ...one, speaks_for: [] })),
  }));
  return { ...queue, persons: page };
};
const review = (load: Load<ReviewState>, options: Parameters<typeof inShell>[2] = {}) =>
  inShell("review", <ReviewView load={load} onRetry={nothing} dispatch={nothing} onTab={nothing} />, options);
const conflict = problemOf(new CommandError("CONFLICT", "you have already settled this question in a terminal"));
/** The second question: the agent says that it is no person. */
const skipFirst: ReviewEvent = { type: "skipped" };

// --- sources ----------------------------------------------------------------------------------------------

const sources = (load: Load<ReturnType<typeof sourcesData>>) => <SourcesView load={load} onRetry={nothing} onRefresh={nothing} today={TODAY} />;
const sourcesData = (store: Store) => ({ sites: store.sites(), queue: store.queue(), sessions: store.sessions().sessions, broken: store.improve().broken });

/** As the command tells it: the day is not known any more, and the site can still be on. */
const endedLogin = (data: ReturnType<typeof sourcesData>) => ({
  ...data,
  sites: { ...data.sites, sites: data.sites.sites.map((site) => (site.site === "x" ? { ...site, state: "on" as const, login_ends: null, login_over: true, why: "its login has ended" } : site)) },
});

export const gallery: Record<string, States> = {
  overview: {
    ready: { render: () => inShell("overview", overview(loaded(overviewData(ready())))), prototype: "/" },
    empty: { render: () => inShell("overview", overview(loaded(overviewData(empty()))), { store: empty }), prototype: "/?scenario=empty" },
    large: { render: () => inShell("overview", overview(loaded(overviewData(large()))), { store: large }), prototype: "/?scenario=large" },
    ...common("overview", "/", (load) => overview(load ?? loaded(overviewData(ready())))),
    estimate: { render: () => inShell("overview", overview(loaded(estimated(large()))), { store: large }), prototype: "/?scenario=large" },
    "no-key": { render: () => inShell("overview", <Locked why="no-key" />, { store: empty }), prototype: "/" },
    "used-link": { render: () => inShell("overview", <Locked why="used-link" />, { store: empty }), prototype: "/" },
    "by-a-program": { render: () => inShell("overview", overview(loaded(overviewData(ready()))), { byProgram: true }), prototype: "/" },
  },
  search: {
    ready: { render: () => search(answered(ready(), "sell a breakout")), prototype: "/search?q=sell+a+breakout" },
    loading: { render: () => search(typedOnly()), prototype: "/search?q=breakout&scenario=loading" },
    empty: { render: () => search(startSearch()), prototype: "/search" },
    error: { render: () => search(typedOnly({ type: "failed", problem: problemOf(broken()) })), prototype: "/search?q=breakout&scenario=error" },
    slow: { render: () => search(typedOnly({ type: "slow" })), prototype: "/search?q=breakout&scenario=slow" },
    large: { render: () => search(answered(large(), "breakout volume", {}, 200), { store: large }), prototype: "/search?q=breakout+volume&scenario=large" },
    typing: {
      render: () => search(after(answered(ready(), "sell a breakout"), { type: "typed", text: "sell a breakout early" }, { type: "asked" })),
      prototype: "/search?q=sell+a+breakout&scenario=slow",
    },
    narrowed: {
      render: () => search(answered(ready(), "breakout", { type: "cards", category: "trade_management", persons: "2" })),
      prototype: "/search?q=breakout&type=cards&category=trade_management&persons=2",
    },
    "no-hits": { render: () => search(answered(ready(), "coffee harvest in Brazil")), prototype: "/search?q=coffee+harvest+in+Brazil" },
    "helper-off": { render: () => search(answered(ready(), "sell a breakout", {}, 1840), { helper: OFF }), prototype: "/search?q=sell+a+breakout&scenario=helper-off" },
  },
  card: {
    ready: { render: () => inShell("card", card(40, cardData(ready(), 40))), prototype: "/card/40" },
    large: { render: () => inShell("card", card(9, cardData(large(), 9)), { store: large }), prototype: "/card/9?scenario=large" },
    explained: { render: () => inShell("card", card(46, cardData(ready(), 46))), prototype: "/card/46" },
    suspended: { render: () => inShell("card", card(45, cardData(suspended(), 45))), prototype: "/card/45" },
    missing: { render: () => inShell("card", card(99_999, failed(new CommandError("NOT_FOUND", "card 99999 not found")))), prototype: "/card/99999" },
    ...common("card", "/card/40", (load) => card(40, load ?? cardData(ready(), 40))),
  },
  people: {
    ready: { render: () => inShell("people", people({ id: ILSE, person: loaded(personData(ready(), ILSE)) })), prototype: `/people/${ILSE}` },
    empty: { render: () => inShell("people", people({}, empty), { store: empty }), prototype: "/people?scenario=empty" },
    large: { render: () => inShell("people", people({ id: "long-name", person: loaded(personData(large(), "long-name")) }, large), { store: large }), prototype: "/people/long-name?scenario=large" },
    list: { render: () => inShell("people", people({})), prototype: "/people" },
    missing: { render: () => inShell("people", people({ id: "nobody", person: failed(new CommandError("NOT_FOUND", "person nobody not found")) })), prototype: "/people/nobody" },
    ...common("people", `/people/${ILSE}`, (load) =>
      people({ id: ILSE, person: load ?? loaded(personData(ready(), ILSE)), ...(load?.status === "loading" ? { people: load } : {}) }),
    ),
  },
  graph: {
    ready: { render: () => inShell("graph", graph(START, graphOf(ready(), START, 1))), prototype: `/graph/${START}` },
    "two-steps": { render: () => inShell("graph", graph(START, graphOf(ready(), START, 2), { depth: "2" })), prototype: `/graph/${START}, then How far: Two steps` },
    empty: { render: () => inShell("graph", <GraphStartView load={loaded([])} onRetry={nothing} />, { store: empty }), prototype: "/graph?scenario=empty" },
    large: {
      render: () => inShell("graph", graph("term:breakout", graphOf(large(), "term:breakout", 2), { depth: "2", selected: "card:1000" }), { store: large }),
      prototype: "/graph/term:breakout?scenario=large",
    },
    start: {
      render: () =>
        inShell(
          "graph",
          <GraphStartView
            onRetry={nothing}
            load={loaded(
              ready()
                .people()
                .persons.slice(0, 8)
                .map((row) => ({ id: row.id, name: row.canonical_name, cards: row.cards, work: row.affiliation ?? "" })),
            )}
          />,
        ),
      prototype: "/graph",
    },
    list: { render: () => inShell("graph", graph(START, graphOf(ready(), START, 1), { view: "list" })), prototype: `/graph/${START}` },
    alone: { render: () => inShell("graph", graph(START, graphOf(ready(), START, 1), { kinds: [] })), prototype: `/graph/${START}` },
    missing: { render: () => inShell("graph", graph("card:99999", failed(new CommandError("NOT_FOUND", "card:99999 not found")))), prototype: "/graph/card:99999" },
    ...common("graph", `/graph/${START}`, (load) => graph(START, load ?? graphOf(ready(), START, 1))),
  },
  sources: {
    ready: { render: () => inShell("sources", sources(loaded(sourcesData(ready())))), prototype: "/sources" },
    empty: { render: () => inShell("sources", sources(loaded(sourcesData(empty()))), { store: empty }), prototype: "/sources?scenario=empty" },
    large: { render: () => inShell("sources", sources(loaded(sourcesData(large()))), { store: large }), prototype: "/sources?scenario=large" },
    "login-ended": { render: () => inShell("sources", sources(loaded(endedLogin(sourcesData(ready()))))), prototype: "/sources" },
    ...common("sources", "/sources", (load) => sources(load ?? loaded(sourcesData(ready())))),
  },
  review: {
    ready: { render: () => review(judged(ready(), "people")), prototype: "/review" },
    loading: { render: () => review(loading), prototype: "/review?scenario=loading" },
    empty: { render: () => review(judged(empty(), "people"), { store: empty }), prototype: "/review?scenario=empty" },
    error: { render: () => review(failed()), prototype: "/review?scenario=error" },
    slow: { render: () => review(slow), prototype: "/review?scenario=slow" },
    large: { render: () => review(judged(large(), "people"), { store: large }), prototype: "/review?scenario=large" },
    proposal: { render: () => review(judged(ready(), "people", { type: "asked_for_proposal" })), prototype: "/review" },
    compare: { render: () => review(judged(ready(), "people", skipFirst, same)), prototype: "/review/people/109" },
    saving: { render: () => review(judged(ready(), "people", same)), prototype: "/review?scenario=slow" },
    saved: { render: () => review(judged(ready(), "people", same, { type: "saved" })), prototype: "/review" },
    several: { render: () => review(judged(ready(), "people", same, { type: "saved" }, same, { type: "took_proposal" }, { type: "saved" })), prototype: "/review" },
    full: { render: () => review(judgedIn(fullList(), "people")), prototype: "/review" },
    dropped: { render: () => review(judgedIn(changed(), "people")), prototype: "/review" },
    page: { render: () => review(judgedIn(aboutPage(), "people")), prototype: "/review" },
    "by-a-program": { render: () => review(judgedIn({ ...ready().reviews(), can_answer: false }, "people"), { byProgram: true }), prototype: "/review" },
    failed: { render: () => review(judged(ready(), "people", same, { type: "failed", problem: conflict })), prototype: "/review?scenario=save-fails" },
    contradiction: { render: () => review(judged(ready(), "contradictions", { type: "drafted", draft: { whenA: "the stock is far above its average" } })), prototype: "/review/contradictions" },
    "contradiction-waits": { render: () => review(judged(ready(), "contradictions", apart, { type: "saved" })), prototype: "/review/contradictions" },
    sample: { render: () => review(judged(ready(), "samples")), prototype: "/review/samples" },
    wrong: { render: () => review(judged(ready(), "samples", { type: "drafted", draft: { cause: "asked" } })), prototype: "/review/samples" },
    settled: { render: () => review(judged(ready(), "settled")), prototype: "/review/settled" },
    reopening: { render: () => review(judged(ready(), "settled", { type: "reopening", id: 97 })), prototype: "/review/settled" },
    "helper-off": { render: () => review(judged(ready(), "people"), { helper: OFF }), prototype: "/review?scenario=helper-off" },
  },
  improvement: {
    ready: { render: () => inShell("improvement", <ImprovementView load={loaded(ready().improve())} onRetry={nothing} />), prototype: "/improvement" },
    empty: { render: () => inShell("improvement", <ImprovementView load={loaded(empty().improve())} onRetry={nothing} />, { store: empty }), prototype: "/improvement?scenario=empty" },
    large: { render: () => inShell("improvement", <ImprovementView load={loaded(large().improve())} onRetry={nothing} />, { store: large }), prototype: "/improvement?scenario=large" },
    ...common("improvement", "/improvement", (load) => <ImprovementView load={load ?? loaded(ready().improve())} onRetry={nothing} />),
  },
};

