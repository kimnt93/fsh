import {
  CommandError,
  type AgentSession,
  type Answer,
  type CardWhy,
  type Contradiction,
  type ContradictionState,
  type FshApi,
  type Gap,
  type Graph,
  type HelperStatus,
  type HitType,
  type ImproveStatus,
  type Person,
  type PersonCard,
  type PersonCards,
  type PersonReview,
  type PersonRow,
  type QueueItem,
  type Rulebook,
  type Run,
  type SearchQuery,
  type SearchResult,
  type Site,
  type Sites,
  type Stats,
  type Timeline,
  type Waiting,
  type Why,
} from "../src/contract/fsh";
import { clean, parse } from "./clean";
import { QUIET, type Fetch } from "./door";

// The calls of the screens on the real commands. Each is one question to `fsh dashboard`; what a
// command answers in another form than the contract says is put right here, and nowhere else.

export interface ClientOptions {
  fetch: Fetch;
  /** Asked before each question: another tab may have got a newer one. */
  key: () => Promise<string | null>;
  /** The server does not know the key. */
  onLocked: () => void;
  /** For whom the commands answer: "person", or "agent" when a program has started the dashboard. */
  onAsksAs: (caller: string) => void;
}

/** Longer than any command takes that still has an answer. */
const PATIENCE_MS = 60_000;
/** The server takes no longer question. */
const MOST_WORDS = 500;
const ROWS = "200";

type Values = Record<string, string | number | undefined>;
interface Envelope {
  ok?: boolean;
  data?: unknown;
  warnings?: string[];
  meta?: { elapsed_ms?: number };
  error?: { code?: string; message?: string; hint?: string | null; retry_after_sec?: number | null };
}

// --- what the commands answer where it differs from the contract ---------------------------------------------

type RawStats = Omit<Stats, "cards_by_support" | "support_estimate"> & { cards_by_support: { looked_at: number; of: number; bins: Stats["cards_by_support"] } };
type RawWhy = Omit<Why, "stance" | "taken_back"> & { stance: Why["stance"] | "refines"; taken_back?: string | null; taken_back_why?: string | null };
type RawCard = Omit<CardWhy, "why"> & { why: RawWhy[] };
type RawPersonCards = Omit<PersonCards, "categories"> & { categories: Record<string, (Omit<PersonCard, "stance"> & { stance: RawWhy["stance"] })[]> };
type RawSite = Omit<Site, "login_ends"> & { login_ends?: string | null };
type RawSession = Omit<AgentSession, "session"> & { id: number };
interface RawQuestions {
  waiting: { open: number; owner: number };
  reviews: Omit<PersonReview, "passage">[];
}
type RawContradiction = Omit<Contradiction, "when_a" | "when_b"> & { when_a?: string | null; when_b?: string | null };
interface RawContradictions {
  contradictions: RawContradiction[];
  counts: Record<ContradictionState, number>;
}

/** A quote that makes a claim more precise speaks for it. */
const sideOf = (stance: Why["stance"] | "refines") => (stance === "refines" ? "supports" : stance);

function whyOf({ taken_back, taken_back_why, stance, ...rest }: RawWhy): Why {
  return { ...rest, stance: sideOf(stance), taken_back: taken_back ? { at: taken_back, reason: taken_back_why ?? null } : null };
}

/** The newest first, and those that were taken back at the end. */
const byDay = (a: Why, b: Why) => Number(a.taken_back !== null) - Number(b.taken_back !== null) || b.day_said.localeCompare(a.day_said) || b.citation_id - a.citation_id;

const work = <T extends { profession: string | null }>(one: T) => ({ ...one, profession: one.profession ?? "other" });

const questionOf = (row: RawQuestions["reviews"][number]): PersonReview => ({ ...row, passage: row.examples[0]?.text.around ?? null });

const contradictionOf = (row: RawContradiction): Contradiction => ({ ...row, when_a: row.when_a ?? null, when_b: row.when_b ?? null });

/** Nothing is measured yet, and nothing is asked. */
const NOTHING_MEASURED: ImproveStatus = { line: 90, periods: [], versions: [], gates: [], owner_minutes: [], minutes_limit: 10, minutes_per_100_cards: 0, broken: [], paused_sources: [] };

/** Where a command says that there is none, and that is a good answer. */
const orNothing = <T>(answer: Promise<Answer<T>>, data: T): Promise<Answer<T>> =>
  answer.catch((error: unknown) => {
    if (error instanceof CommandError && error.code === "NOT_FOUND") {
      return { data, warnings: [], meta: { elapsed_ms: 0 } };
    }
    throw error;
  });

const isAbort = (error: unknown) => error instanceof DOMException && error.name === "AbortError";

export function createClient({ fetch, key, onLocked, onAsksAs }: ClientOptions): FshApi {
  async function ask<T>(name: string, values: Values = {}, signal?: AbortSignal): Promise<Answer<T>> {
    const given = Object.entries(values).flatMap(([one, value]) => (value === undefined ? [] : [[one, String(value)]]));
    const patience = AbortSignal.timeout(PATIENCE_MS);
    let answer: Response;
    let text: string;
    try {
      const own = await key();
      signal?.throwIfAborted();
      answer = await fetch(`/api/${name}${given.length > 0 ? `?${new URLSearchParams(given)}` : ""}`, {
        headers: own === null ? {} : { "X-Fsh-Key": own },
        signal: signal ? AbortSignal.any([signal, patience]) : patience,
        ...QUIET,
      });
      text = await answer.text();
    } catch (error) {
      if (signal?.aborted || isAbort(error)) {
        throw new DOMException("The question was cancelled", "AbortError");
      }
      throw patience.aborted
        ? new CommandError("TIMEOUT", "no answer came for a minute", "ask again, or look into the terminal of the dashboard")
        : new CommandError("NO_SERVER", "the dashboard does not answer", "`fsh dashboard` in a terminal starts it again");
    }
    const caller = answer.headers.get("X-Fsh-Asks-As");
    if (caller !== null) {
      onAsksAs(caller);
    }
    let said: Envelope;
    try {
      said = parse(text) as Envelope;
    } catch {
      throw new CommandError("INTERNAL", "the answer could not be read", "ask again");
    }
    if (said.ok !== true) {
      const { code = "INTERNAL", message = "the answer could not be read", hint = null, retry_after_sec = null } = said.error ?? {};
      if (answer.status === 403) {
        onLocked();
      }
      throw new CommandError(code, message, hint, retry_after_sec);
    }
    return { data: said.data as T, warnings: said.warnings ?? [], meta: { elapsed_ms: said.meta?.elapsed_ms ?? 0 } };
  }

  async function asked<Raw, T>(name: string, values: Values, signal: AbortSignal | undefined, put: (raw: Raw) => T): Promise<Answer<T>> {
    const answer = await ask<Raw>(name, values, signal);
    return { ...answer, data: put(answer.data) };
  }

  /** How many of each type the last search has found, for the same words and filters. */
  let counted: { question: string; facets: SearchResult["facets"] } = { question: "", facets: {} };

  function search({ text, types, limit, ...filters }: SearchQuery, signal?: AbortSignal): Promise<Answer<SearchResult>> {
    const words = [...clean(text)].slice(0, MOST_WORDS).join("");
    const question = JSON.stringify([words, filters]);
    const type: HitType | undefined = types.length === 1 ? types[0] : undefined;
    const values = {
      q: words,
      types: type,
      limit,
      kind: filters.kind,
      category: filters.category,
      "evidence-min": filters.evidence_min,
      "min-persons": filters.min_persons,
    };
    return asked<SearchResult, SearchResult>("search", values, signal, (raw) => {
      // With one type chosen the command counts only that one; the numbers of the others stay.
      const before = counted.question === question ? counted.facets : {};
      const facets = type === undefined ? raw.facets : { ...before, [type]: raw.facets[type] ?? 0 };
      counted = { question, facets };
      return { ...raw, facets };
    });
  }

  const contradictions = (values: Values, signal?: AbortSignal) => ask<RawContradictions>("contradictions", values, signal);
  const questions = (values: Values, signal?: AbortSignal) => ask<RawQuestions>("questions", { status: "owner", ...values }, signal);

  async function waiting(signal?: AbortSignal): Promise<Answer<Waiting>> {
    const [people, cards] = await Promise.all([questions({ limit: 1 }, signal), contradictions({ limit: 1 }, signal)]);
    return {
      ...people,
      data: {
        for_the_owner: { person: people.data.waiting.owner, contradiction: cards.data.counts.open, sample: 0 },
        for_an_agent: people.data.waiting.open,
        contradictions: cards.data.counts,
      },
    };
  }

  return {
    helper: (signal) => ask<HelperStatus>("helper", {}, signal),
    stats: (signal) =>
      asked<RawStats, Stats>("stats", {}, signal, ({ cards_by_support: { looked_at, of, bins }, ...rest }) => ({
        ...rest,
        cards_by_support: bins,
        support_estimate: looked_at < of ? { looked_at, of } : null,
      })),
    runs: (signal) => ask<{ runs: Run[] }>("runs", {}, signal),
    waiting,
    gaps: (signal) => ask<{ gaps: Gap[] }>("gaps", {}, signal),
    improve: () => Promise.resolve({ data: NOTHING_MEASURED, warnings: [], meta: { elapsed_ms: 0 } }),
    search,
    card: (id, signal) => asked<RawCard, CardWhy>("card", { id }, signal, (raw) => ({ ...raw, why: raw.why.map(whyOf).sort(byDay) })),
    // A card without a live quote stands in no graph, but it has its page.
    timeline: (node, signal) => orNothing(ask<Timeline>("timeline", { node }, signal), { node: { id: node, type: "card", label: node, value: null }, months: [] }),
    contradictions: async (card, signal) => {
      const answer = await contradictions({ status: "any", card, limit: ROWS }, signal);
      return { ...answer, data: answer.data.contradictions.filter((row) => row.state !== "withdrawn").map(contradictionOf) };
    },
    people: (signal) => asked<{ persons: PersonRow[] }, { persons: PersonRow[] }>("people", {}, signal, ({ persons }) => ({ persons: persons.map(work) })),
    person: (id, signal) => asked<Person, Person>("person", { id }, signal, work),
    personCards: (id, signal) =>
      asked<RawPersonCards, PersonCards>("cards-of", { id }, signal, (raw) => ({
        ...raw,
        categories: Object.fromEntries(Object.entries(raw.categories).map(([category, cards]) => [category, cards.map((card) => ({ ...card, stance: sideOf(card.stance) }))])),
      })),
    questionsAbout: async (id, signal) => {
      const answer = await questions({ person: id, limit: ROWS }, signal);
      return { ...answer, data: answer.data.reviews.map(questionOf) };
    },
    rulebook: (id, signal) => orNothing(ask<{ skills: Rulebook[] }>("rulebook", { id }, signal), { skills: [] }),
    graph: ({ node, depth, from, to, limit }, signal) => ask<Graph>("graph", { node, depth, from, to, limit }, signal),
    sites: (signal) => asked<Omit<Sites, "sites"> & { sites: RawSite[] }, Sites>("sites", {}, signal, (raw) => ({ ...raw, sites: raw.sites.map((site) => ({ ...site, login_ends: site.login_ends ?? null })) })),
    queue: (signal) => asked<{ items: QueueItem[] }, { items: QueueItem[]; total: number }>("queue", {}, signal, ({ items }) => ({ items, total: items.length })),
    sessions: (signal) => asked<{ sessions: RawSession[] }, { sessions: AgentSession[] }>("sessions", {}, signal, ({ sessions }) => ({ sessions: sessions.map(({ id, ...rest }) => ({ ...rest, session: id })) })),
    reviews: async (signal) => {
      const [people, cards] = await Promise.all([questions({ limit: ROWS }, signal), contradictions({ limit: ROWS }, signal)]);
      return {
        ...people,
        data: {
          waiting: { person: people.data.waiting.owner, contradiction: cards.data.counts.open, sample: 0 },
          for_an_agent: people.data.waiting.open,
          persons: people.data.reviews.map(questionOf),
          contradictions: cards.data.contradictions.map(contradictionOf),
          samples: [],
        },
      };
    },
    decide: () => Promise.reject(new CommandError("UNSUPPORTED", "the page saves nothing", "`fsh review list` in a terminal shows the same questions")),
  };
}
