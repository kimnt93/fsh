// The data contract of the dashboard: what the screens get, field by field, and the calls they make.
// live/client.ts asks `fsh dashboard`, which runs a fixed list of reading commands; src/mocks answers
// the same calls from invented data. `make live` walks over these types and compares each field with
// the real answers, so a field stands here only when a command gives it, and may be null only when a
// row can lack it. `decide` has no command here: an answer waits in the browser until a terminal has it.

// --- the envelope ------------------------------------------------------------------------------------------

/** The JSON that every command prints when it worked. */
export interface Answer<T> {
  data: T;
  warnings: string[];
  meta: { elapsed_ms: number };
}

/** The `error` of the envelope: a stable code, a sentence, and what to do about it. */
export class CommandError extends Error {
  readonly code: string;
  readonly hint: string | null;
  readonly retry_after_sec: number | null;

  constructor(code: string, message: string, hint: string | null = null, retryAfterSec: number | null = null) {
    super(message);
    this.name = "CommandError";
    this.code = code;
    this.hint = hint;
    this.retry_after_sec = retryAfterSec;
  }
}

// --- shared pieces ----------------------------------------------------------------------------------------

export type Stance = "supports" | "disputes";
export type EvidenceLevel = "anecdotal" | "claimed" | "backtested" | "audited";
export type CardKind = "rule" | "setup" | "observation" | "mechanism" | "definition" | "metric" | "practice";
export type Category =
  | "setup_and_screening"
  | "entry_and_execution"
  | "trade_management"
  | "risk_and_sizing"
  | "psychology_and_review"
  | "market_dynamics"
  | "concept"
  | "research_method";
/** The side that the evidence is on; "none" is the middle of the scale. */
export type ClaimSide = "for" | "against" | "none";
export type MatchStatus = "confirmed" | "needs_review" | "rejected";

/** How well this store backs a claim: 100 x (10 + for) / (20 + for + against), rounded down. */
export interface Support {
  value: number | null;
  for: number;
  against: number;
  people_for: number;
  people_against: number;
}

// --- fsh daemon status ------------------------------------------------------------------------------------

/** Only the fields that the dashboard shows. `why` says why none runs. */
export type HelperStatus =
  | { running: true; up_sec: number; answered: number; memory_mb: number }
  | { running: false; why: string };

// --- fsh stats, fsh run list, fsh gap list --------------------------------------------------------------

export interface Stats {
  tables: Record<string, number>;
  contents_by_status: Record<string, number>;
  cards_by_status: Record<string, number>;
  cards_by_category: Partial<Record<Category, number>>;
  open_gaps: number;
  queue_by_status: Record<string, number>;
  /** Active cards by the tens of their support today: `from` 0, 10, ... 90. */
  cards_by_support: { from: number; cards: number }[];
  /** A large store looks at some of its cards only, and works the numbers out from them. null: it has counted them all. */
  support_estimate: { looked_at: number; of: number } | null;
}

export interface Run {
  id: number;
  skill: string;
  goal: string | null;
  harness: string | null;
  model: string | null;
  started_at: string;
  finished_at: string | null;
  outcome: "success" | "partial" | "failed" | "aborted" | null;
  stats: Record<string, number>;
  errors: string[];
}

export interface Gap {
  id: number;
  query: string;
  verdict: "no_answer" | "weak_answer" | "conflicting";
  status: "open" | "exploring" | "filled" | "wont_fill";
  asked_count: number;
  created_at: string;
}

/** The counts of `fsh review list`: what waits for the owner, for an agent, and how the contradictions stand. */
export interface Waiting {
  for_the_owner: Record<ReviewType, number>;
  for_an_agent: number;
  contradictions: Record<ContradictionState, number>;
}

// --- fsh search -------------------------------------------------------------------------------------------

export type HitType = "cards" | "persons" | "contents" | "skills";

export interface SearchQuery {
  text: string;
  types: HitType[];
  kind?: CardKind | undefined;
  category?: Category | undefined;
  evidence_min?: EvidenceLevel | undefined;
  min_persons?: number | undefined;
  limit: number;
}

export interface HitMeta {
  kind?: CardKind;
  category?: Category | string;
  evidence_level?: EvidenceLevel;
  persons?: number;
  citations?: number;
  who?: string[];
  cards?: number;
  platform?: string;
  content_type?: string;
  published_at?: string | null;
  segment?: number;
  person_id?: string;
  person?: string;
  /** The support of a card today, so that a hit says how sure the store is. */
  support?: Support;
  /** What a person does, to tell two people of one name apart. */
  profession?: string | null;
  affiliation?: string | null;
}

export interface Hit {
  type: HitType;
  id: string;
  title: string;
  /** Plain text; a match stands between « and ». */
  snippet: string;
  score: number;
  /** The place of the hit in each index that has it: `vec` by meaning, all others by words. */
  ranks: Record<string, number>;
  relevance: number;
  /** Of a text; null when none is known. */
  url?: string | null;
  meta: HitMeta;
}

export interface SearchResult {
  query: string;
  mode: "hybrid" | "lexical" | "semantic";
  total: number;
  /** How many hits of each type there are; a type is missing when only another one was asked for. */
  facets: Partial<Record<HitType, number>>;
  results: Hit[];
}

// --- fsh card get --why --links ---------------------------------------------------------------------------

export interface Why {
  citation_id: number;
  /** Empty when a program has started the dashboard and the browser has read the page. */
  quote: string;
  stance: Stance;
  /** True: the quote stands word for word in the stored text. */
  quote_verified: boolean;
  content_id: string;
  title: string | null;
  link: string | null;
  place: { segment_seq: number; start_sec?: number; end_sec?: number; page?: number };
  day_said: string;
  day_given_by_source: string | null;
  day_stored: string;
  logged_in_browser: boolean;
  /** `id` is null when it is not settled who speaks. */
  person: {
    id: string | null;
    name: string | null;
    handle: string | null;
    role: string | null;
    link: MatchStatus | null;
    settled_by: "proof" | "owner" | "agent" | "not recorded" | null;
  };
  /** What this quote counts today. null: nothing, because it was taken back; `side` null: nothing, because of a newer one. */
  counts: {
    side: "for" | "against" | null;
    person: string | null;
    evidence_level: EvidenceLevel;
    days_old: number;
    age_share: number;
    weight: number;
  } | null;
  /** When the quote was taken back, and why. */
  taken_back: { at: string; reason: string | null } | null;
}

export type Relation = "related" | "contradicts" | "refines" | "prerequisite" | "example_of";

export interface CardLink {
  from_card: number;
  to_card: number;
  relation: Relation;
  rationale: string | null;
  /** The card at the other end, so that a link reads as a sentence and not as a number. */
  other: { id: number; subject: string; support: Support };
}

export interface Card {
  id: number;
  kind: CardKind;
  domain: string;
  category: Category;
  subject: string;
  claim: string;
  action: string | null;
  horizon: string | null;
  evidence_level: EvidenceLevel;
  invalidation: string | null;
  notes: string | null;
  status: "active" | "suspended" | "retired" | "merged";
  merged_into: number | null;
  created_at: string;
  conditions: string[];
  instruments: string[];
  terms: string[];
  stats: { citations: number; persons: number; contents: number; contradictions: number };
  support: Support;
}

export interface SupportPart {
  side: "for" | "against";
  /** null: all voices of whom it is not settled who they are; together they count once. */
  person: { id: string; name: string } | null;
  evidence_level: EvidenceLevel;
  weight: number;
  /** The other card by which this person counts, when it is not by a quote of this one. */
  through_card: number | null;
}

export interface CardWhy extends Card {
  /** One entry for each person who counts, also those who count through a card that contradicts this one. */
  parts: SupportPart[];
  /** The newest first; those that were taken back at the end. */
  why: Why[];
  links: CardLink[];
}

// --- fsh timeline -----------------------------------------------------------------------------------------

export interface Timeline {
  node: GraphNode;
  months: Month[];
}

export interface Month {
  month: string;
  for: number;
  against: number;
  /** Of a card: its support at the end of the month. */
  support?: number | null;
  /** Of anything else: how many of its cards have another number than a month before. */
  changed?: number;
}

// --- fsh person list | get | cards | merges, fsh rulebook -------------------------------------------------

export interface PersonRow {
  id: string;
  canonical_name: string;
  profession: string;
  affiliation: string | null;
  cards: number;
  appearances: number;
  sources: number;
  /** Questions about this person that wait for the owner. */
  questions: number;
}

export interface PersonLink {
  id: number;
  url: string;
  kind: string;
  platform: string;
  handle: string | null;
  /** Null while the owner is asked about it. */
  confidence: number | null;
  match_status: MatchStatus;
  evidence: string | null;
}

export interface Person {
  id: string;
  canonical_name: string;
  profession: string;
  affiliation: string | null;
  bio: string | null;
  relevance: string | null;
  homepage: string | null;
  created_at: string;
  aliases: { alias: string; platform: string }[];
  stats: { cards: number; appearances: number; sources: number };
  links: PersonLink[];
  sources: { id: string; title: string | null; platform: string; contents: number; fetched: number; mined: number }[];
  /** What the owner has settled about this person, with the number of the question, to take it back. */
  settled: { review_id: number; answer: "same" | "not-same"; about: PersonReview["about"]; mention: Mention; proof: string[]; at: string }[];
}

export interface PersonCard {
  id: number;
  subject: string;
  claim: string;
  kind: CardKind;
  evidence_level: EvidenceLevel;
  support: Support;
  /** On which side this person stands. */
  stance: Stance;
}

export interface PersonCards {
  person_id: string;
  total: number;
  categories: Partial<Record<Category, PersonCard[]>>;
}

export interface Rulebook {
  title: string;
  category: string;
  summary: string | null;
  updated_at: string;
  rules: { rule: string; card_ids: number[] }[];
}

// --- fsh graph --------------------------------------------------------------------------------------------

export type NodeType = "card" | "person" | "term" | "content";

export interface GraphNode {
  id: string;
  type: NodeType;
  label: string;
  /** The support of a card today; nothing else has one. */
  value: number | null;
}

export type EdgeKind = "said" | "from" | "about" | "owns" | "agrees" | "disagrees" | Relation;

export interface GraphEdge {
  a: string;
  b: string;
  kind: EdgeKind;
  n: number;
  since: string;
}

export interface GraphQuery {
  node: string;
  depth: 1 | 2;
  from?: string | undefined;
  to?: string | undefined;
  limit: number;
}

export interface Graph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  cut: boolean;
  /** Exact up to 5,000. */
  total: number;
  /** Present and true when there are more than 5,000. */
  more?: true;
}

// --- fsh site list, fsh queue list, fsh agent sessions ----------------------------------------------------

export interface Site {
  site: string;
  state: "on" | "off" | "stopped";
  why?: string;
  hosts: string[];
  login: "needed" | "if asked" | "for paid texts" | "none";
  steps_used: number;
  steps_limit: number;
  /** The day on which the imported login ends; null without a login. Never a cookie name or value. */
  login_ends: string | null;
  /** A login was there and has ended: nothing is read before the next import, also where the site is on. */
  login_over: boolean;
}

export interface OpenSource {
  source: string;
  hosts: string[];
  seconds_between: number;
  per_day: number;
}

export interface Sites {
  sites: Site[];
  open: OpenSource[];
}

export interface QueueItem {
  id: number;
  target: string;
  target_kind: string;
  platform: string;
  action: string;
  reason: string | null;
  priority: number;
  status: "pending" | "in_progress" | "done" | "failed" | "deferred" | "skipped";
  attempts: number;
  not_before: string | null;
  last_error: string | null;
}

/** One locked session of the reading agent. */
export interface AgentSession {
  session: number;
  kind: "read" | "cards";
  site: string | null;
  program: string;
  model: string;
  started_at: string;
  finished_at: string | null;
  items: number;
  result: "found" | "nothing_new" | "not_readable" | "cards" | "no_cards" | null;
  calls: number;
  /** Requests that the guard has stopped. */
  blocked: number;
  /** Why the session was stopped before its end, else null. */
  stopped: string | null;
}

// --- fsh review list | decide -----------------------------------------------------------------------------

export type ReviewType = "person" | "contradiction" | "sample";
export type PersonAnswer = "same" | "not-same" | "new" | "no-person" | "owner";

export interface Mention {
  role?: string;
  name?: string;
  platform?: string;
  handle?: string;
  affiliation?: string;
}

export interface Candidate {
  who: string;
  /** Only where a text is asked about: beside a row they would tell what an agent has said. */
  points?: number;
  speaks_for: string[];
  speaks_against: string[];
  known: {
    names: string[];
    employer?: string;
    accounts?: { platform: string; handle?: string; account_id?: string }[];
    pages?: { url: string }[];
  };
}

export interface ReviewDecision {
  answer: PersonAnswer;
  person_id: string | null;
  reason: string;
  quote: string | null;
  by: "agent" | "owner";
  created_at: string;
}

/** What an agent has answered to a question that waits for the owner. It is shown after their own answer. */
export interface Proposal {
  answer: PersonAnswer;
  person_id: string | null;
  ground: string | null;
  reason: string;
  quote: string | null;
}

export interface PersonReview {
  id: number;
  about: "mention" | "appearance" | "link";
  status: "open" | "owner" | "settled";
  mention: Mention;
  candidates: Candidate[];
  why?: string;
  texts: number;
  examples: { content_id: string; title: string | null; url: string | null; text: { title?: string | null; around?: string | null; others?: string[] } }[];
  cards: number;
  /** The words around the name in the first text, plain text. */
  passage: string | null;
  /** The page that a question about a link asks about. */
  page: string | null;
  /** What tells the question from the same one with anything else in it; an answer carries it. Null when it does not wait. */
  mark: string | null;
  proposal: Proposal | null;
  /** The answers of a settled one. */
  decisions: ReviewDecision[];
}

export interface ContradictionSide {
  id: number;
  kind: CardKind;
  claim: string;
  conditions: string[];
  support: Support;
}

export type ContradictionState = "open" | "explained" | "withdrawn";

export interface Contradiction {
  id: number;
  state: ContradictionState;
  since: string;
  days: number;
  by: "agent" | "owner";
  reason: string;
  a: ContradictionSide;
  b: ContradictionSide;
  /** The conditions of an explained one. */
  when_a: string | null;
  when_b: string | null;
  /** As the mark of a question about a person; the page works it out. */
  mark: string;
}

/** One card drawn to be judged, as it was made. Neither who or what has made it stands here nor what a judge has said: both would lead the answer. */
export interface Sample {
  id: number;
  card: { id: number; subject: string; claim: string; conditions?: string[]; numbers?: Record<string, number | string>; invalidation?: string };
  quote: string;
  person: string | null;
  title: string | null;
  link: string | null;
  day_said: string;
  /** What tells this card from the same one after a change; an answer carries it. */
  mark: string;
}

/** When cards are drawn again: with so many more new ones, or on that day. Without a day one is enough; with 0 it happens when an agent works next. */
export interface NextSample {
  cards_missing: number;
  day: string | null;
}

/** An answer that waits in this browser until the owner has typed its command, with the question as it is now. */
export interface Held<Given, Question> {
  decision: Given;
  question: Question;
}

/** An answer that has left the list although this page did not see it stored. */
export interface Dropped {
  /** Null: the list itself could not be read. */
  about: { type: ReviewType; id: number } | null;
  why: "changed" | "settled" | "unreadable";
}

export interface ReviewQueue {
  /** Without those that have an answer on the list. */
  waiting: Record<ReviewType, number>;
  /** Questions that an agent has not looked at yet. */
  for_an_agent: number;
  /** Those that wait and have no answer yet, and those that the owner has settled. */
  persons: PersonReview[];
  contradictions: Contradiction[];
  samples: Sample[];
  /** Null: no version of the instructions for cards is in use. */
  next_sample: NextSample | null;
  held: { persons: Held<PersonDecision, PersonReview>[]; contradictions: Held<ContradictionDecision, Contradiction>[]; samples: Held<SampleDecision, Sample>[] };
  dropped: Dropped[];
  /** False when a program has started the dashboard: only the owner answers. */
  can_answer: boolean;
}

export interface PersonDecision {
  type: "person";
  id: number;
  /** Of the question as it stood on the screen. */
  mark: string;
  as: Exclude<PersonAnswer, "owner">;
  /** Whom `same` and `not-same` name. */
  person: string | null;
  /** From the first look at the question to the answer, at most 300; null when the owner had seen the proposal before. */
  seconds: number | null;
}

export interface ContradictionDecision {
  type: "contradiction";
  id: number;
  mark: string;
  as: "explained" | "withdrawn";
  reason: string;
  when_a?: string;
  when_b?: string;
}

export type SampleCause = "quote" | "condition" | "person" | "worthless";

export interface SampleDecision {
  type: "sample";
  id: number;
  /** Of the card as it stood on the screen. */
  mark: string;
  as: "right" | "wrong" | "unclear";
  /** Why it is wrong; null for every other answer. */
  cause: SampleCause | null;
  /** From the first look at the card to the answer, at most 300. */
  seconds: number | null;
}

export type Decision = PersonDecision | ContradictionDecision | SampleDecision;

// --- fsh improve status -----------------------------------------------------------------------------------

/** Judged cards of one period of one version, with its 95 % Wilson interval, all in percent. */
export interface PrecisionPeriod {
  skill: string;
  version: string;
  from: string;
  to: string;
  judged: number;
  /** Those of them that the owner has judged; the others are the answers of a session. */
  by_you: number;
  right: number;
  low: number;
  high: number;
}

export interface SkillVersion {
  skill: string;
  version: string;
  state: "draft" | "active" | "frozen" | "retired";
  since: string;
  cards: number;
  why: string | null;
}

export interface GateResult {
  skill: string;
  version: string;
  at: string;
  wins: number;
  losses: number;
  cases: number;
  /** Of so many runs each: how often the old and the new version did the named mistake right. */
  mistake: { runs: number; old: number; new: number };
  passed: boolean;
}

export interface BrokenSteps {
  site: string;
  since: string;
  what: string;
}

export interface ImproveStatus {
  line: number;
  periods: PrecisionPeriod[];
  versions: SkillVersion[];
  gates: GateResult[];
  owner_minutes: { week: string; minutes: number }[];
  /** At most so many owner minutes for 100 new cards. */
  minutes_limit: number;
  minutes_per_100_cards: number;
  broken: BrokenSteps[];
  paused_sources: { title: string; platform: string; contents: number; since: string }[];
}

// --- the calls --------------------------------------------------------------------------------------------

/** Every call takes a signal: a screen that closes, or a newer question, cancels what it started. */
export interface FshApi {
  helper(signal?: AbortSignal): Promise<Answer<HelperStatus>>;
  stats(signal?: AbortSignal): Promise<Answer<Stats>>;
  runs(signal?: AbortSignal): Promise<Answer<{ runs: Run[] }>>;
  waiting(signal?: AbortSignal): Promise<Answer<Waiting>>;
  gaps(signal?: AbortSignal): Promise<Answer<{ gaps: Gap[] }>>;
  improve(signal?: AbortSignal): Promise<Answer<ImproveStatus>>;
  search(query: SearchQuery, signal?: AbortSignal): Promise<Answer<SearchResult>>;
  card(id: number, signal?: AbortSignal): Promise<Answer<CardWhy>>;
  timeline(node: string, signal?: AbortSignal): Promise<Answer<Timeline>>;
  contradictions(card: number, signal?: AbortSignal): Promise<Answer<Contradiction[]>>;
  people(signal?: AbortSignal): Promise<Answer<{ persons: PersonRow[] }>>;
  person(id: string, signal?: AbortSignal): Promise<Answer<Person>>;
  personCards(id: string, signal?: AbortSignal): Promise<Answer<PersonCards>>;
  /** The questions for the owner in which this person is a candidate. */
  questionsAbout(id: string, signal?: AbortSignal): Promise<Answer<PersonReview[]>>;
  rulebook(id: string, signal?: AbortSignal): Promise<Answer<{ skills: Rulebook[] }>>;
  graph(query: GraphQuery, signal?: AbortSignal): Promise<Answer<Graph>>;
  sites(signal?: AbortSignal): Promise<Answer<Sites>>;
  queue(signal?: AbortSignal): Promise<Answer<{ items: QueueItem[]; total: number }>>;
  sessions(signal?: AbortSignal): Promise<Answer<{ sessions: AgentSession[] }>>;
  reviews(signal?: AbortSignal): Promise<Answer<ReviewQueue>>;
  /** Puts an answer on the list in this browser. Nothing is stored before the owner has typed the command in a terminal. */
  decide(decision: Decision): Promise<Answer<{ id: number }>>;
  /** Takes an answer from that list again, or a line about one that has left it. */
  takeBack(about: Dropped["about"]): Promise<Answer<{ id: number | null }>>;
}
