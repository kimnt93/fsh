import {
  CommandError,
  type AgentSession,
  type Answer,
  type CardWhy,
  type Contradiction,
  type ContradictionState,
  type Decision,
  type Dropped,
  type FshApi,
  type Gap,
  type Graph,
  type HelperStatus,
  type HitType,
  type ImproveStatus,
  type NextSample,
  type Person,
  type PersonAnswer,
  type PersonCard,
  type PersonCards,
  type PersonReview,
  type PersonRow,
  type ReviewQueue,
  type ReviewType,
  type QueueItem,
  type Rulebook,
  type Run,
  type Sample,
  type SearchQuery,
  type SearchResult,
  type Site,
  type Sites,
  type Stats,
  type Timeline,
  type Waiting,
  type Why,
} from "../src/contract/fsh";
import { answerWord, cardWord, MOST_ANSWERS } from "../src/screens/review/commands";
import { Answers, markOf, type AnswerPlace, type Kept } from "./answers";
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
  /** Where the answers wait for the terminal. */
  place: AnswerPlace;
}

/** Longer than any command takes that still has an answer. */
const PATIENCE_MS = 60_000;
/** The server takes no longer question. */
const MOST_WORDS = 500;
const ROWS = 200;
/** Every question there is, as far as the server takes a number. */
const ALL_ROWS = 9999;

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
/** Without `login_ends` there was never a login; with null it has ended. */
type RawSite = Omit<Site, "login_ends" | "login_over"> & { login_ends?: string | null };
type RawSession = Omit<AgentSession, "session"> & { id: number };
/** Its fields depend on what it asks about, and on whether it waits (then without a word of an agent) or is settled. */
type RawQuestion = Pick<PersonReview, "id" | "about" | "mention" | "cards"> &
  Partial<Pick<PersonReview, "status" | "texts" | "examples" | "mark" | "proposal" | "decisions" | "why">> & {
    candidates: (Pick<PersonReview["candidates"][number], "who" | "known"> & Partial<PersonReview["candidates"][number]>)[];
    text?: PersonReview["examples"][number]["text"];
    appearance?: { content_id: string | null; role: string | null; title: string | null; url: string | null };
    link?: { url: string };
  };
interface RawQuestions {
  waiting: { open: number; owner: number };
  reviews: RawQuestion[];
}
type RawContradiction = Omit<Contradiction, "when_a" | "when_b" | "mark"> & { when_a?: string | null; when_b?: string | null };
interface RawContradictions {
  contradictions: RawContradiction[];
  counts: Record<ContradictionState, number>;
}

interface RawSamples {
  waiting: number;
  reviews: Sample[];
  next: NextSample | null;
}

/** A quote that makes a claim more precise speaks for it. */
const sideOf = (stance: Why["stance"] | "refines") => (stance === "refines" ? "supports" : stance);

function whyOf({ taken_back, taken_back_why, stance, ...rest }: RawWhy): Why {
  return { ...rest, stance: sideOf(stance), taken_back: taken_back ? { at: taken_back, reason: taken_back_why ?? null } : null };
}

/** The newest first, and those that were taken back at the end. */
const byDay = (a: Why, b: Why) => Number(a.taken_back !== null) - Number(b.taken_back !== null) || b.day_said.localeCompare(a.day_said) || b.citation_id - a.citation_id;

const work = <T extends { profession: string | null }>(one: T) => ({ ...one, profession: one.profession ?? "other" });

/** The tables write `not_same`, and so do the decisions that come out of them. */
const answerOf = (answer: string) => answer.replace("_", "-") as PersonAnswer;

/** A question about a text, about one appearance and about one page, in one form. */
function questionOf({ text, appearance, link, ...row }: RawQuestion): PersonReview {
  const examples = row.examples ?? (appearance?.content_id ? [{ content_id: appearance.content_id, title: appearance.title, url: appearance.url, text: text ?? {} }] : []);
  const role = row.mention.role ?? appearance?.role;
  return {
    id: row.id,
    about: row.about,
    status: row.status ?? "owner",
    mention: role ? { ...row.mention, role } : row.mention,
    candidates: row.candidates.map((one) => ({ ...one, speaks_for: one.speaks_for ?? [], speaks_against: one.speaks_against ?? [] })),
    ...(row.why ? { why: row.why } : {}),
    texts: row.texts ?? examples.length,
    examples,
    cards: row.cards,
    passage: examples[0]?.text.around ?? null,
    page: link?.url ?? null,
    mark: row.mark ?? null,
    proposal: row.proposal ?? null,
    decisions: (row.decisions ?? []).map((made) => ({ ...made, answer: answerOf(made.answer) })),
  };
}

const contradictionOf = (row: RawContradiction): Contradiction => ({ ...row, when_a: row.when_a ?? null, when_b: row.when_b ?? null, mark: markOf(row) });

/** What to do about an ended login the page says itself. */
function siteOf({ why, login_ends, ...site }: RawSite): Site {
  const over = login_ends === null;
  return { ...site, ...(why === undefined ? {} : { why: over && why.startsWith(LOGIN_OVER) ? LOGIN_OVER : why }), login_ends: login_ends ?? null, login_over: over };
}
const LOGIN_OVER = "its login has ended";

type RawGraph = Omit<Graph, "nodes"> & { nodes: (Graph["nodes"][number] | { id: string; type: "source" })[] };
/** The accepted picture has four kinds of nodes: no sources, and no lines to them. */
function graphOf({ nodes, edges, total, ...rest }: RawGraph): Graph {
  const kept = nodes.filter((node) => node.type !== "source");
  const gone = new Set(nodes.filter((node) => node.type === "source").map((node) => node.id));
  return { ...rest, nodes: kept, edges: edges.filter((edge) => edge.kind !== "owns" && !gone.has(edge.a) && !gone.has(edge.b)), total: rest.more ? total : total - gone.size };
}

/** Where a command says that there is none, and that is a good answer. */
const orNothing = <T>(answer: Promise<Answer<T>>, data: T): Promise<Answer<T>> =>
  answer.catch((error: unknown) => {
    if (error instanceof CommandError && error.code === "NOT_FOUND") {
      return { data, warnings: [], meta: { elapsed_ms: 0 } };
    }
    throw error;
  });

const isAbort = (error: unknown) => error instanceof DOMException && error.name === "AbortError";

/** Where an answer stands on the list. */
const LISTS = { person: "persons", contradiction: "contradictions", sample: "samples" } as const;

interface Marked {
  id: number;
  mark: string | null;
}
const same = (a: Marked) => (b: Marked) => a.id === b.id && a.mark === b.mark;
const NO_META = { warnings: [], meta: { elapsed_ms: 0 } };

export function createClient({ fetch, key, onLocked, onAsksAs, place }: ClientOptions): FshApi {
  let caller = "";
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
    const asksAs = answer.headers.get("X-Fsh-Asks-As");
    if (asksAs !== null) {
      caller = asksAs;
      onAsksAs(asksAs);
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
  /** What waits for the owner, as `fsh persons review` asks it: without a word of an agent, whose proposal stands apart (DSH-R11). */
  const questions = (values: Values, signal?: AbortSignal) => ask<RawQuestions>("questions", { status: "owner", blind: "yes", ...values }, signal);
  /** The cards that were drawn for the owner, without who or what has made one. */
  const drawn = (values: Values, signal?: AbortSignal) => ask<RawSamples>("samples", values, signal);
  /** The last answer first. */
  const answered = (signal?: AbortSignal) => ask<RawQuestions>("questions", { status: "settled", by: "owner", limit: ROWS }, signal);

  let list: Promise<Answers> | null = null;
  /** The list of the home folder that this server reads. It is asked once: another server has another key, and with it comes another client. */
  function answers(): Promise<Answers> {
    list ??= ask<{ home?: string }>("helper").then(({ data }) => new Answers(place, data.home ?? ""));
    list.catch(() => {
      list = null;
    });
    return list;
  }
  const NOTHING: Kept = { persons: [], contradictions: [], samples: [], dropped: [] };
  /** Below an agent program the list of the owner is neither shown nor touched. */
  const isOwner = () => caller === "person";
  async function kept(signal?: AbortSignal): Promise<Kept> {
    const own = await answers();
    signal?.throwIfAborted();
    return isOwner() ? own.read() : NOTHING;
  }

  async function waiting(signal?: AbortSignal): Promise<Answer<Waiting>> {
    const held = await kept(signal);
    const limit = (rows: unknown[]) => (rows.length > 0 ? ROWS : 1);
    const [people, cards, samples] = await Promise.all([
      questions({ limit: limit(held.persons) }, signal),
      contradictions({ limit: limit(held.contradictions) }, signal),
      drawn({ limit: limit(held.samples) }, signal),
    ]);
    // Only what still waits is taken off: the rest is stored by now, and Review finds that out.
    const still = (rows: Marked[], given: Marked[]) => given.filter((one) => rows.some(same(one))).length;
    return {
      ...people,
      data: {
        for_the_owner: {
          person: people.data.waiting.owner - still(people.data.reviews.map(questionOf), held.persons),
          contradiction: cards.data.counts.open - still(cards.data.contradictions.map(contradictionOf), held.contradictions),
          sample: samples.data.waiting - still(samples.data.reviews, held.samples),
        },
        for_an_agent: people.data.waiting.open,
        contradictions: cards.data.counts,
      },
    };
  }

  /** Both lists as they are, and each answer beside its question. What was stored has left the questions; that, and not the word of anybody, takes it off the list. */
  async function reviews(signal?: AbortSignal): Promise<Answer<ReviewQueue>> {
    const own = await answers();
    let [people, settled, cards, samples] = await Promise.all([questions({ limit: ROWS }, signal), answered(signal), contradictions({ limit: ROWS }, signal), drawn({ limit: ROWS }, signal)]);
    const before = isOwner() ? own.read() : NOTHING;
    let closed: Contradiction[] = [];
    let judged: Sample[] = [];
    const missing = (rows: { id: number }[], among: { id: number }[]) => rows.some((one) => !among.some((row) => row.id === one.id));
    if (missing(before.persons, [...people.data.reviews, ...settled.data.reviews])) {
      // Behind the first rows, or stored between the two answers: all that waits, and after it what is settled.
      people = await questions({ limit: ALL_ROWS }, signal);
      settled = await answered(signal);
    }
    if (missing(before.contradictions, cards.data.contradictions)) {
      cards = await contradictions({ limit: ALL_ROWS }, signal);
      closed = (await contradictions({ status: "any", limit: ALL_ROWS }, signal)).data.contradictions.filter((row) => row.state !== "open").map(contradictionOf);
    }
    if (missing(before.samples, samples.data.reviews)) {
      samples = await drawn({ limit: ALL_ROWS }, signal);
      judged = (await drawn({ status: "settled", limit: ALL_ROWS }, signal)).data.reviews;
    }
    signal?.throwIfAborted();
    const open = people.data.reviews.map(questionOf);
    const done = settled.data.reviews.map((row) => questionOf({ ...row, status: "settled" }));
    const pairs = cards.data.contradictions.map(contradictionOf);
    const held = isOwner() ? await own.change((now) => compared(now, { open, done, pairs, closed, cards: samples.data.reviews, judged })) : NOTHING;
    const beside = <Given extends Marked, Question extends Marked>(given: Given[], rows: Question[]) =>
      given.flatMap((decision) => {
        const question = rows.find((row) => row.id === decision.id);
        return question ? [{ decision, question }] : [];
      });
    const persons = beside(held.persons, open);
    const between = beside(held.contradictions, pairs);
    const each = beside(held.samples, samples.data.reviews);
    const free = <Row extends { id: number }>(rows: Row[], given: { decision: { id: number } }[]) => rows.filter((row) => !given.some(({ decision }) => decision.id === row.id));
    return {
      ...people,
      data: {
        waiting: { person: people.data.waiting.owner - persons.length, contradiction: cards.data.counts.open - between.length, sample: samples.data.waiting - each.length },
        for_an_agent: people.data.waiting.open,
        persons: [...free(open, persons), ...done],
        contradictions: free(pairs, between),
        samples: free(samples.data.reviews, each),
        next_sample: samples.data.next,
        held: { persons, contradictions: between, samples: each },
        dropped: held.dropped,
        can_answer: isOwner(),
      },
    };
  }

  async function ownersList(): Promise<Answers> {
    const own = await answers();
    if (!isOwner()) {
      throw new CommandError("UNSUPPORTED", "a program has started this dashboard, and only you answer", "start `fsh dashboard` yourself, in a terminal of your own");
    }
    return own;
  }

  async function decide(decision: Decision): Promise<Answer<{ id: number }>> {
    const own = await ownersList();
    if (decision.type === "person" && answerWord(decision) === null) {
      throw new CommandError("VALIDATION_ERROR", "the command of this page cannot name this person", "answer this question in a terminal with `fsh persons review`");
    }
    if (decision.type === "sample" && cardWord(decision) === null) {
      throw new CommandError("VALIDATION_ERROR", "the command of this page cannot say this answer", "load the page again");
    }
    const name = LISTS[decision.type];
    await own.change((now) => {
      const rows: Decision[] = now[name];
      const there = rows.find((one) => one.id === decision.id);
      if (there && JSON.stringify(there) !== JSON.stringify(decision)) {
        throw new CommandError("CONFLICT", "another window of this browser has put an answer to this question on the list", "take that one back first");
      }
      if (!there && rows.length >= MOST_ANSWERS) {
        throw new CommandError("CONFLICT", `the list holds ${MOST_ANSWERS} answers`, "store these first, in a terminal");
      }
      const dropped = now.dropped.filter((one) => one.about?.type !== decision.type || one.about.id !== decision.id);
      return there ? { ...now, dropped } : { ...now, dropped, [name]: [...rows, decision] };
    });
    return { data: { id: decision.id }, ...NO_META };
  }

  async function takeBack(about: Dropped["about"]): Promise<Answer<{ id: number | null }>> {
    await (await ownersList()).change((now) => ({
      persons: now.persons.filter((one) => about?.type !== "person" || one.id !== about.id),
      contradictions: now.contradictions.filter((one) => about?.type !== "contradiction" || one.id !== about.id),
      samples: now.samples.filter((one) => about?.type !== "sample" || one.id !== about.id),
      dropped: now.dropped.filter((one) => (about === null ? one.about !== null : one.about?.type !== about.type || one.about.id !== about.id)),
    }));
    return { data: { id: about?.id ?? null }, ...NO_META };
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
    improve: (signal) => ask<ImproveStatus>("improvement", {}, signal),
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
      const { persons } = await kept(signal);
      return { ...answer, data: answer.data.reviews.map(questionOf).filter((row) => !persons.some(same(row))) };
    },
    rulebook: (id, signal) => orNothing(ask<{ skills: Rulebook[] }>("rulebook", { id }, signal), { skills: [] }),
    graph: ({ node, depth, from, to, limit }, signal) => asked<RawGraph, Graph>("graph", { node, depth, from, to, limit }, signal, graphOf),
    sites: (signal) => asked<Omit<Sites, "sites"> & { sites: RawSite[] }, Sites>("sites", {}, signal, (raw) => ({ ...raw, sites: raw.sites.map(siteOf) })),
    queue: (signal) => asked<{ items: QueueItem[] }, { items: QueueItem[]; total: number }>("queue", {}, signal, ({ items }) => ({ items, total: items.length })),
    sessions: (signal) => asked<{ sessions: RawSession[] }, { sessions: AgentSession[] }>("sessions", {}, signal, ({ sessions }) => ({ sessions: sessions.map(({ id, ...rest }) => ({ ...rest, session: id })) })),
    reviews,
    decide,
    takeBack,
  };
}

interface Rows {
  open: Marked[];
  done: Marked[];
  pairs: Marked[];
  closed: Contradiction[];
  cards: Marked[];
  judged: Marked[];
}
/** The list against the questions as they are now. An answer stays while its question reads the same; it leaves without a line only when the owner's own answer stands there. */
function compared(now: Kept, { open, done, pairs, closed, cards, judged }: Rows): Kept {
  const dropped: Dropped[] = [];
  const stays = (type: ReviewType, waiting: Marked[], stored: { id: number }[]) => (one: Marked) => {
    const there = waiting.find((row) => row.id === one.id);
    if (there?.mark === one.mark) {
      return true;
    }
    if (there || !stored.some((row) => row.id === one.id)) {
      dropped.push({ about: { type, id: one.id }, why: there ? "changed" : "settled" });
    }
    return false;
  };
  const persons = now.persons.filter(stays("person", open, done));
  const contradictions = now.contradictions.filter(stays("contradiction", pairs, closed.filter((row) => row.by === "owner")));
  const samples = now.samples.filter(stays("sample", cards, judged));
  const gone = persons.length < now.persons.length || contradictions.length < now.contradictions.length || samples.length < now.samples.length;
  return gone ? { persons, contradictions, samples, dropped: [...now.dropped, ...dropped] } : now;
}
