import type {
  AgentSession,
  Gap,
  Graph,
  GraphEdge,
  GraphNode,
  ImproveStatus,
  PersonReview,
  PersonReviewGap,
  PrecisionPeriod,
  QueueItem,
  Rulebook,
  Run,
  Sample,
  Site,
  SiteGap,
  Sites,
} from "../contract/fsh";
import { fillerCards } from "./filler";
import type { World } from "./store";
import { address, cards, contradictions, dice, links, people, texts, type WorldCard, type WorldPerson } from "./world";

// The named sets of the design: a normal day, the first start, and the most a command answers with
// every awkward text in it. The clock of all of them is `now` in design.json, 1 December 2026.

const site = (
  name: string,
  state: Site["state"],
  login: Site["login"],
  used: number,
  limit: number,
  more: Partial<Site & SiteGap> = {},
): Site & SiteGap => ({
  site: name,
  state,
  hosts: [`${name}.com`],
  login,
  steps_used: used,
  steps_limit: limit,
  login_ends: null,
  ...more,
});

const sites = (): Sites => ({
  sites: [
    site("x", "stopped", "needed", 48, 60, {
      why: "the site showed a check for robots on 30 November at 21:14",
      login_ends: "2027-01-14",
    }),
    site("reddit", "on", "if asked", 22, 60),
    site("youtube", "on", "none", 60, 60),
    site("substack", "on", "for paid texts", 0, 60, { login_ends: "2026-12-06" }),
    site("linkedin", "stopped", "needed", 0, 20, { why: "its login ended on 19 November", login_ends: "2026-11-19" }),
    site("facebook", "off", "needed", 0, 20, { why: "its warning changed on 2 November; read it and type the name again" }),
    site("telegram", "off", "none", 0, 60),
    site("tradingview", "off", "if asked", 0, 60),
    site("seekingalpha", "off", "if asked", 0, 20),
  ],
  open: [
    { source: "arxiv", hosts: ["arxiv.org"], seconds_between: 15, per_day: 1000 },
    { source: "openalex", hosts: ["openalex.org"], seconds_between: 1, per_day: 1000 },
    { source: "crossref", hosts: ["api.crossref.org"], seconds_between: 2, per_day: 1000 },
    { source: "bluesky", hosts: ["bsky.app"], seconds_between: 1, per_day: 1000 },
    { source: "podcast", hosts: ["podcasts.apple.com"], seconds_between: 3, per_day: 1000 },
    { source: "github", hosts: ["github.com"], seconds_between: 1, per_day: 1440 },
    { source: "page", hosts: ["*"], seconds_between: 5, per_day: 200 },
  ],
});

const queueItem = (id: number, target: string, platform: string, reason: string, more: Partial<QueueItem> = {}): QueueItem => ({
  id,
  target,
  target_kind: "url",
  platform,
  action: "fetch",
  reason,
  priority: 0.8,
  status: "pending",
  attempts: 0,
  not_before: null,
  last_error: null,
  ...more,
});

const queue = () => ({
  total: 14,
  items: [
    queueItem(812, address("podcast", "/sc-139"), "podcast", "new episode of a known show", { status: "in_progress", attempts: 1 }),
    queueItem(813, address("arxiv", "/mk-2502"), "arxiv", "cited by How long does a breakout last?"),
    queueItem(809, address("substack", "/tested-rules"), "substack", "a source of Dov Castellane"),
    queueItem(801, address("forum", "/9120"), "forum", "answers the question about weekend risk", {
      status: "failed",
      attempts: 5,
      last_error: "the page did not answer five times",
    }),
    queueItem(815, "size after a losing streak", "search", "a question without an answer", { target_kind: "query" }),
  ],
});

const session = (number: number, started: string, more: Partial<AgentSession>): AgentSession => ({
  session: number,
  kind: "read",
  site: null,
  program: "claude",
  model: "claude-sonnet-5-6",
  started_at: started,
  finished_at: null,
  items: 0,
  result: null,
  calls: 0,
  calls_limit: 40,
  blocked: 0,
  stopped: null,
  ...more,
});

const sessions = (): AgentSession[] => [
  session(58, "2026-12-01T08:51:00Z", { site: "reddit", items: 6, calls: 11 }),
  session(57, "2026-12-01T07:30:00Z", { kind: "cards", finished_at: "2026-12-01T07:38:00Z", items: 4, result: "found", calls: 19 }),
  session(56, "2026-11-30T21:06:00Z", {
    site: "x",
    finished_at: "2026-11-30T21:14:00Z",
    items: 9,
    calls: 23,
    blocked: 2,
    stopped: "the site showed a check for robots",
  }),
  session(55, "2026-11-30T19:20:00Z", { site: "youtube", finished_at: "2026-11-30T19:33:00Z", items: 19, result: "found", calls: 28 }),
  session(41, "2026-11-24T18:02:00Z", { site: "substack", finished_at: "2026-11-24T18:05:00Z", result: "not_readable", calls: 6 }),
];

const run = (id: number, skill: string, goal: string, started: string, more: Partial<Run> = {}): Run => ({
  id,
  skill,
  goal,
  harness: "claude-code",
  model: "claude-sonnet-5-6",
  started_at: started,
  finished_at: started.replace(/:\d\d:00Z$/, ":58:00Z"),
  outcome: "success",
  stats: {},
  errors: [],
  ...more,
});

const runs = (): Run[] => [
  run(214, "fsh-read", "read reddit: weekend risk of breakouts", "2026-12-01T08:51:00Z", { finished_at: null, outcome: null }),
  run(213, "fsh-cards", "mine Second Close 138", "2026-12-01T07:30:00Z", { stats: { cards: 4 } }),
  run(212, "fsh-read", "read x: new posts of Noor Haddix", "2026-11-30T21:06:00Z", {
    outcome: "partial",
    stats: { items: 9 },
    errors: ["SITE_STOPPED"],
  }),
  run(211, "fsh-people", "find the accounts of Ilse Verhoorn", "2026-11-30T16:40:00Z", { stats: { questions: 2 } }),
  run(210, "fsh-cards", "mine The Long End 91", "2026-11-29T10:12:00Z", { outcome: "failed", errors: ["QUOTE_NOT_FOUND"] }),
];

const gaps = (): Gap[] => [
  { id: 31, query: "How do traders size up again after a losing streak?", verdict: "weak_answer", status: "open", asked_count: 4, created_at: "2026-11-02T10:00:00Z" },
  { id: 34, query: "Do breakouts work in bonds?", verdict: "no_answer", status: "open", asked_count: 2, created_at: "2026-11-21T10:00:00Z" },
  { id: 35, query: "What happens to small caps when rates fall?", verdict: "no_answer", status: "open", asked_count: 1, created_at: "2026-11-28T10:00:00Z" },
];

/** The 95 % Wilson interval of `right` out of `judged`, in percent. */
export function wilson(right: number, judged: number): { low: number; high: number } {
  const z = 1.96;
  const share = right / judged;
  const middle = share + (z * z) / (2 * judged);
  const spread = z * Math.sqrt((share * (1 - share)) / judged + (z * z) / (4 * judged * judged));
  const scale = 1 + (z * z) / judged;
  const percent = (value: number) => Math.round((value / scale) * 1000) / 10;
  return { low: percent(middle - spread), high: percent(middle + spread) };
}

const period = (skill: string, version: string, from: string, to: string, right: number, judged = 20): PrecisionPeriod => ({
  skill,
  version,
  from,
  to,
  judged,
  right,
  ...wilson(right, judged),
});

const OLD = "7d1e04b2c9af";
const NEW = "c41b90d8e3f6";
const PEOPLE = "12ab77f0c5d1";

const improve = (): ImproveStatus => ({
  line: 90,
  periods: [
    period("fsh-cards", OLD, "2026-07-01", "2026-07-31", 17),
    period("fsh-cards", OLD, "2026-08-01", "2026-08-31", 14),
    period("fsh-cards", NEW, "2026-09-07", "2026-09-30", 19),
    period("fsh-cards", NEW, "2026-10-01", "2026-10-31", 20),
    period("fsh-cards", NEW, "2026-11-01", "2026-11-30", 18),
    period("fsh-people", PEOPLE, "2026-09-01", "2026-09-30", 18),
    period("fsh-people", PEOPLE, "2026-10-01", "2026-10-31", 19),
    period("fsh-people", PEOPLE, "2026-11-01", "2026-11-30", 19),
  ],
  versions: [
    { skill: "fsh-cards", version: NEW, state: "active", since: "2026-09-07", cards: 61, why: null },
    { skill: "fsh-cards", version: OLD, state: "frozen", since: "2026-08-31", cards: 75, why: "31 of its last 40 judged cards were right: at best 87.7 %, below 90 %" },
    { skill: "fsh-people", version: PEOPLE, state: "active", since: "2026-08-20", cards: 0, why: null },
    { skill: "fsh-answer", version: "e09c1174ab62", state: "draft", since: "2026-11-25", cards: 0, why: "it has no test cases yet" },
  ],
  gates: [
    { skill: "fsh-cards", version: NEW, at: "2026-09-06", wins: 14, losses: 3, cases: 60, p: 0.006, passed: true },
    { skill: "fsh-people", version: "9f30be21d774", at: "2026-10-18", wins: 8, losses: 2, cases: 60, p: 0.055, passed: false },
  ],
  owner_minutes: [
    { week: "2026-10-26", minutes: 9 },
    { week: "2026-11-02", minutes: 14 },
    { week: "2026-11-09", minutes: 6 },
    { week: "2026-11-16", minutes: 11 },
    { week: "2026-11-23", minutes: 8 },
  ],
  minutes_limit: 10,
  minutes_per_100_cards: 7.4,
  broken: [{ site: "substack", since: "2026-11-24", what: "two reads in a row found no author and no date" }],
  paused_sources: [{ title: "Daily market chatter", platform: "forum", contents: 20, since: "2026-11-17" }],
});

const known = (id: string, extra: Partial<PersonReview["candidates"][number]["known"]> = {}) => {
  const one = people.find((each) => each.id === id);
  if (!one) {
    throw new Error(`the mock store has no person ${id}`);
  }
  return {
    names: [one.name],
    ...(one.affiliation === null ? {} : { employer: one.affiliation }),
    accounts: one.accounts.filter((account) => account.status === "confirmed").map(({ platform, handle }) => ({ platform, handle })),
    ...extra,
  };
};

const review = (input: Partial<PersonReview & PersonReviewGap> & Pick<PersonReview, "id" | "mention" | "candidates">): PersonReview & PersonReviewGap => ({
  about: "mention",
  status: "owner",
  points: input.candidates[0]?.points ?? 0,
  texts: 1,
  examples: [],
  cards: 1,
  decisions: [],
  passage: null,
  ...input,
});

const example = (id: string, title: string, platform: string, others: string[]) => ({
  content_id: id,
  title,
  url: address(platform, `/${id.split(":").at(-1) ?? id}`),
  text: { title, others },
});

const reviews = (): World["reviews"] => ({
  waiting: { person: 3, contradiction: 1, sample: 2 },
  for_an_agent: 5,
  contradictions: [],
  persons: [
    review({
      id: 112,
      mention: { role: "guest", name: "I. Verhoorn", affiliation: "Delft" },
      cards: 4,
      texts: 2,
      passage:
        "… and with me today is I. Verhoorn from Delft, who has spent ten years counting how long trends live. Welcome. — Thank you. The short answer is: not as long as people hope …",
      examples: [example("podcast:sc-138", "Second Close 138: how long do trends live?", "podcast", ["Tobin Harkwell"])],
      candidates: [
        {
          who: "ilse-verhoorn",
          points: 45,
          speaks_for: ["similar name (10)", "same employer (15)", "account links to the page (20)"],
          speaks_against: [],
          known: known("ilse-verhoorn", { pages: ["verhoorn.example"] }),
        },
      ],
      decisions: [
        {
          answer: "owner",
          person_id: "ilse-verhoorn",
          reason: "The show introduces the guest by the subject of two papers, and nobody else we know works on it.",
          quote: "who has spent ten years counting how long trends live",
          by: "agent",
          created_at: "2026-11-29T18:20:00Z",
          proposed: "same",
          ground: "detail",
        },
      ],
    }),
    review({
      id: 109,
      mention: { role: "account", platform: "x", handle: "harkwell_dray", name: "Harkwell & Dray" },
      cards: 2,
      passage: "Harkwell & Dray: our letter for the third quarter is out. Read it on our site.",
      examples: [example("x:hd-10", "Post of Harkwell & Dray", "x", [])],
      candidates: [
        {
          who: "tobin-harkwell",
          points: 25,
          speaks_for: ["similar name (10)", "same employer (15)"],
          speaks_against: ["the account speaks as “our”"],
          known: known("tobin-harkwell"),
        },
      ],
      decisions: [
        {
          answer: "owner",
          person_id: null,
          reason: "It is the account of the firm, not of the person.",
          quote: "our letter for the third quarter is out",
          by: "agent",
          created_at: "2026-11-28T11:02:00Z",
          proposed: "no-person",
          ground: "company",
        },
      ],
    }),
    review({
      id: 104,
      mention: { role: "author", name: "Kofi Brantsworth", affiliation: "Harbour College" },
      passage: "Kofi Brantsworth teaches bread baking at Harbour College and trades in the evening.",
      examples: [example("web:bw-3", "Ten evenings with a chart", "website", ["Mona Reedfield"])],
      candidates: [
        {
          who: "kofi-brantsworth",
          points: 20,
          speaks_for: ["equal full name (20)"],
          speaks_against: ["another employer: Harbour College"],
          known: known("kofi-brantsworth"),
        },
      ],
      decisions: [
        {
          answer: "owner",
          person_id: null,
          reason: "Another job in another field; only the name is equal.",
          quote: "teaches bread baking at Harbour College",
          by: "agent",
          created_at: "2026-11-27T09:40:00Z",
          proposed: "new",
          ground: "not-true",
        },
      ],
    }),
    review({
      id: 97,
      status: "settled",
      mention: { role: "guest", name: "Marit S. Reyes", affiliation: "Northlight" },
      examples: [example("podcast:sc-126", "Second Close 126: after the breakout", "podcast", ["Tobin Harkwell"])],
      candidates: [
        {
          who: "marit-solvang-reyes",
          points: 65,
          speaks_for: ["page links to the account (40)", "similar name (10)", "same employer (15)"],
          speaks_against: [],
          known: known("marit-solvang-reyes"),
        },
      ],
      decisions: [
        { answer: "same", person_id: "marit-solvang-reyes", reason: "", quote: null, by: "owner", created_at: "2026-11-24T19:05:00Z" },
      ],
    }),
  ],
  samples: samples(),
});

function samples(): Sample[] {
  return [
    {
      id: 301,
      version: `fsh-cards:${NEW}`,
      drawn_at: "2026-11-30T06:00:00Z",
      card: { id: 45, subject: "Stay out of the first fifteen minutes", claim: "IF market open AND less than 15 minutes since open THEN AVOID new positions" },
      quote: "I sit on my hands for fifteen minutes. The first move is a lie more often than not.",
      person: "Leila Morvannes",
      title: "My three limits for the day",
      link: address("youtube", "/zd-009?t=512s"),
      day_said: "2025-12-08",
    },
    {
      id: 302,
      version: `fsh-cards:${NEW}`,
      drawn_at: "2026-11-30T06:00:00Z",
      card: { id: 49, subject: "Write down the reason before the trade, not after", claim: "writing the reason for a trade before the entry IMPROVES the review of losing trades FOR new traders" },
      quote: "Write the reason down before you buy. Afterwards you will only write an excuse.",
      person: "Yusra Lindqvist",
      title: "Slow Money, Fast Tape",
      link: address("book", "/slow-money"),
      day_said: "2024-04-01",
    },
  ];
}

const rulebooks = (): Record<string, Rulebook[]> => ({
  "marit-solvang-reyes": [
    {
      title: "Entry and execution",
      category: "entry_and_execution",
      summary: "Buys a breakout only with volume, and adds when a pullback holds.",
      updated_at: "2026-11-20",
      rules: [
        { rule: "Volume must be twice its average on the day of the breakout.", card_ids: [44] },
        { rule: "Add when a pullback holds the 20-day average on lighter volume.", card_ids: [54] },
      ],
    },
    {
      title: "Trade management",
      category: "trade_management",
      summary: "Takes a part off early and lets the rest run.",
      updated_at: "2026-11-20",
      rules: [
        { rule: "Sell a quarter to a third after three to five days, trail the rest with the 10-day average.", card_ids: [40] },
        { rule: "A breakout that closes red on its first day is sold.", card_ids: [55] },
      ],
    },
    {
      title: "Risk and sizing",
      category: "risk_and_sizing",
      summary: "One percent of the account at risk, never more.",
      updated_at: "2026-11-20",
      rules: [{ rule: "The loss at the stop is at most 1% of equity.", card_ids: [42] }],
    },
  ],
  "leila-morvannes": [
    {
      title: "Risk and sizing",
      category: "risk_and_sizing",
      summary: "Three limits: per trade, per day, after a streak.",
      updated_at: "2026-10-02",
      rules: [
        { rule: "At most 1% of equity on a trade.", card_ids: [42] },
        { rule: "Two percent down on the day ends the day.", card_ids: [50] },
        { rule: "Half size after three losses in a row.", card_ids: [43] },
      ],
    },
  ],
});

export function readyWorld(): World {
  return {
    people,
    texts,
    cards: [...cards, ...fillerCards(120, 60)],
    links,
    contradictions,
    helper: { running: true, up_sec: 1260, answered: 342, memory_mb: 214 },
    runs: runs(),
    gaps: gaps(),
    sites: sites(),
    queue: queue(),
    sessions: sessions(),
    reviews: reviews(),
    improve: improve(),
    rulebooks: rulebooks(),
  };
}

/** The first start: the program is installed and nothing has been read. */
export function emptyWorld(): World {
  const off = sites();
  return {
    people: [],
    texts: [],
    cards: [],
    links: [],
    contradictions: [],
    helper: { running: true, up_sec: 12, answered: 3, memory_mb: 96 },
    runs: [],
    gaps: [],
    sites: {
      ...off,
      sites: off.sites.map(({ why, ...one }) => ({ ...one, state: "off", steps_used: 0, login_ends: null })),
    },
    queue: { items: [], total: 0 },
    sessions: [],
    reviews: { waiting: { person: 0, contradiction: 0, sample: 0 }, for_an_agent: 0, persons: [], contradictions: [], samples: [] },
    improve: { line: 90, periods: [], versions: [], gates: [], owner_minutes: [], minutes_limit: 10, minutes_per_100_cards: 0, broken: [], paused_sources: [] },
    rulebooks: {},
  };
}

// --- the most a command answers, and every awkward text -----------------------------------------------------

const LONG_NAME = "Maximiliana-Konstantina von Hohenbergen-Sütterlin zu Wasserburg-Oberkirchen";
const UNBROKEN = "Donaudampfschifffahrtselektrizitätenhauptbetriebswerkbauunterbeamtengesellschaft";
const LONG_SUBJECT =
  "Sell a first part of a position after a breakout from a long base only when the volume dries up, the index is above its average and no report is due";
const LONG_CLAIM =
  "IF breakout position from a base of at least twelve weeks AND volume falls below half of its fifty-day average on three days in a row AND the index closes above ma_20 AND no earnings are due within ten trading days THEN EXIT_PARTIAL 1/4-1/3 of position on the open of the next day THEN EXIT remainder in equal parts UNTIL first tf_daily close below ma_10 or a loss of 7% from the highest close, whichever comes first";
const SENTENCE =
  "I have said this on the show many times, and people still write to me about it, so once more and slowly: first the volume goes, then the buyers go, and the price is the last one to leave the room. ";
const LONG_QUOTE = `${SENTENCE.repeat(4)}<b>This is not a tag</b> <script>alert("only text")</script> and ${UNBROKEN} is one word.`;

const awkward: WorldPerson[] = [
  {
    id: "long-name",
    name: LONG_NAME,
    profession: "portfolio_manager",
    affiliation: `Vermögensverwaltungsgesellschaft ${LONG_NAME} & Partners International Holding (Luxembourg)`,
    bio: SENTENCE.repeat(2).trim(),
    relevance: "Publishes long letters.",
    accounts: Array.from({ length: 14 }, (_, index) => ({
      platform: ["x", "youtube", "podcast", "bluesky", "website", "substack", "github"][index % 7] ?? "x",
      handle: index === 0 ? UNBROKEN.toLowerCase() : `very_long_account_name_number_${index + 1}_of_the_same_person`,
      status: index % 4 === 3 ? ("needs_review" as const) : ("confirmed" as const),
      evidence: "a page of the person links to the account, and the account links back to the page of the person",
    })),
  },
  { id: "unbroken", name: UNBROKEN, profession: "researcher", affiliation: null, bio: "One word without a place to break.", relevance: "", accounts: [] },
  { id: "arabic", name: "ليان الصحراوي", profession: "economist", affiliation: "معهد أسواق الواحة", bio: "تكتب عن أسعار الفائدة والائتمان.", relevance: "", accounts: [] },
  { id: "hebrew", name: "נועם בן־עמק", profession: "trader", affiliation: null, bio: "סוחר במניות קטנות.", relevance: "", accounts: [] },
  { id: "japanese", name: "架空野 例子", profession: "analyst", affiliation: "見本証券株式会社", bio: "機械メーカーの受注を調べる。", relevance: "", accounts: [] },
  { id: "short", name: "Bo", profession: "other", affiliation: null, bio: "", relevance: "", accounts: [] },
];

const awkwardCard = (): WorldCard => ({
  id: 9,
  kind: "rule",
  category: "trade_management",
  domain: "trading_strategy",
  subject: LONG_SUBJECT,
  claim: LONG_CLAIM,
  action: "EXIT_PARTIAL",
  horizon: "swing_weeks",
  level: "backtested",
  terms: Object.keys({ breakout: 1, partial_profit: 1, trailing_stop: 1, ma_10: 1, ma_20: 1, volume_surge: 1, earnings: 1, trend_following: 1, stop_loss: 1, pullback: 1 }),
  instruments: ["equities", "small_caps", "etfs", "indices", "futures", "options", "forex", "crypto"],
  conditions: Array.from({ length: 12 }, (_, index) => `condition ${index + 1}: the volume is below half of its fifty-day average, measured at the close`),
  invalidation: "The stock closes back below the breakout level before day three, or the index loses its twenty-day average on heavy volume.",
  created: "2026-01-12",
  quotes: [
    { id: 1, person: "long-name", text: "podcast:sc-118", at: 5025, quote: LONG_QUOTE, stance: "supports", level: "backtested", stored: "2026-01-12", settledBy: "proof" },
    { id: 2, person: "arabic", text: "web:quarrie-credit", at: 0, quote: "أبيع ثلث المركز بعد أربعة أيام، ثم أتبع المتوسط لعشرة أيام.", stance: "supports", level: "claimed", stored: "2026-02-02", settledBy: "proof" },
    { id: 3, person: "japanese", text: "web:fennmark-0326", at: 0, quote: "三日から五日で三分の一を売り、残りは十日線で追いかける。", stance: "disputes", level: "audited", stored: "2026-04-01", settledBy: "proof" },
    { id: 4, person: null, handle: UNBROKEN.toLowerCase(), text: "web:forum-8812", at: 0, quote: "+1", stance: "supports", level: "anecdotal", stored: "2026-08-15", settledBy: "agent" },
    ...Array.from({ length: 26 }, (_, index) => ({
      id: 10 + index,
      person: people[index % people.length]?.id ?? null,
      text: texts[index % 16]?.id ?? "youtube:nl-041",
      at: 60 * index,
      quote: index % 3 === 0 ? "I do the same, only with a fifth." : "I have tried it for a year and went back to holding all of it.",
      stance: index % 3 === 0 ? ("supports" as const) : ("disputes" as const),
      level: "claimed" as const,
      stored: `2026-${String(2 + (index % 9)).padStart(2, "0")}-11`,
      settledBy: "proof" as const,
    })),
  ],
});

/** 500 nodes of a graph with more than 5,000, two steps around one term. */
export function largeGraph(): Graph {
  const roll = dice(23);
  const nodes: GraphNode[] = [{ id: "term:breakout", type: "term", label: "breakout", value: null }];
  const edges: GraphEdge[] = [];
  const day = () => `2026-${String(1 + Math.floor(roll() * 11)).padStart(2, "0")}-05`;
  const filler = fillerCards(120, 1000);
  for (let index = 0; index < 90; index += 1) {
    const id = `card:${1000 + index}`;
    const label = index === 0 ? LONG_SUBJECT : (filler[index]?.subject ?? id);
    nodes.push({ id, type: "card", label, value: Math.round(28 + roll() * 62) });
    edges.push({ a: id, b: "term:breakout", kind: "about", n: 1 + Math.floor(roll() * 5), since: day() });
  }
  const kinds = [
    ["person", "said", 130],
    ["content", "from", 180],
    ["term", "about", 99],
  ] as const;
  for (const [type, kind, count] of kinds) {
    for (let index = 0; index < count; index += 1) {
      const id = `${type}:${type}-${index}`;
      const person = people[index % people.length]?.name ?? id;
      const label =
        type === "person"
          ? index === 0 ? LONG_NAME : `${person} ${index}`
          : type === "content"
            ? `${texts[index % texts.length]?.title ?? id}, part ${index + 1}`
            : `term number ${index + 1}`;
      nodes.push({ id, type, label, value: null });
      const links = roll() < 0.2 ? 2 : 1;
      for (let link = 0; link < links; link += 1) {
        const card = `card:${1000 + Math.floor(roll() ** 1.4 * 90)}`;
        const [a, b] = type === "person" ? [id, card] : [card, id];
        if (!edges.some((edge) => edge.a === a && edge.b === b)) {
          edges.push({ a, b, kind, n: 1 + Math.floor(roll() * 3), since: day() });
        }
      }
    }
  }
  return { nodes, edges, cut: true, total: 5000, more: true };
}

export function largeWorld(): World {
  const base = readyWorld();
  const crowd = Array.from({ length: 1988 }, (_, index): WorldPerson => {
    const one = people[index % people.length] ?? awkward[0];
    if (!one) {
      throw new Error("no people");
    }
    return { ...one, id: `${one.id}-${index + 2}`, name: `${one.name} ${index + 2}`, accounts: [] };
  });
  const first = base.reviews.persons[0];
  return {
    ...base,
    people: [...awkward, ...people, ...crowd],
    cards: [awkwardCard(), ...base.cards],
    links: [
      ...base.links,
      ...Array.from({ length: 9 }, (_, index) => ({ from: 9, to: 40 + index, relation: index % 4 === 0 ? ("contradicts" as const) : ("related" as const), rationale: LONG_SUBJECT })),
    ],
    contradictions: [
      { id: 99, a: 9, b: 41, state: "open", since: "2026-03-01", reason: SENTENCE.repeat(2).trim(), whenA: null, whenB: null },
      ...base.contradictions,
    ],
    runs: base.runs.map((one) => ({ ...one, goal: `${one.goal}: ${LONG_SUBJECT}` })),
    gaps: base.gaps.map((one) => ({ ...one, query: `${one.query} ${LONG_SUBJECT}?`, asked_count: 1204 })),
    counts: {
      tables: { knowledge_cards: 198_412, card_citations: 612_880, persons: 24_117, contents: 88_204, vocabulary: 12_960 },
      cards_by_support: [120, 840, 3_204, 9_811, 18_420, 31_006, 82_540, 39_118, 11_204, 2_149].map((count, tens) => ({ from: tens * 10, cards: count })),
    },
    graph: largeGraph(),
    queue: {
      total: 18_240,
      items: base.queue.items.map((one) => ({ ...one, target: address("forum", `/${UNBROKEN.toLowerCase()}/${one.id}`), reason: LONG_SUBJECT })),
    },
    sites: {
      ...base.sites,
      sites: [
        ...base.sites.sites.map((one) => (one.why === undefined ? one : { ...one, why: `${one.why}; ${LONG_SUBJECT.toLowerCase()}` })),
        ...Array.from({ length: 6 }, (_, index) =>
          site(`forum-${index + 1}.${UNBROKEN.toLowerCase().slice(0, 40)}.example`, "off", "if asked", 0, 20),
        ),
      ],
    },
    sessions: Array.from({ length: 5 }, () => base.sessions).flat().map((one, index) => ({ ...one, session: 400 - index })),
    reviews: {
      ...base.reviews,
      waiting: { person: 1_912, contradiction: 1_044, sample: 2 },
      for_an_agent: 12_044,
      persons: first
        ? [
            {
              ...first,
              mention: { role: "guest", name: LONG_NAME, affiliation: awkward[0]?.affiliation ?? "", platform: "x", handle: UNBROKEN.toLowerCase() },
              passage: LONG_QUOTE,
              cards: 1_204,
              texts: 988,
              candidates: ["long-name", "unbroken", "arabic", "hebrew", "japanese"].map((who, index) => ({
                who,
                points: 65 - index * 10,
                speaks_for: ["page links to the account (40)", "similar name (10)", "same employer (15)", "same co-author or show (10)"].slice(0, 4 - (index % 3)),
                speaks_against: index % 2 === 0 ? [] : ["another ORCID iD than the one that is known of this person"],
                known: {
                  names: [awkward[index]?.name ?? who],
                  employer: awkward[index]?.affiliation ?? "Northlight Capital",
                  accounts: Array.from({ length: 5 - index }, (_, each) => ({ platform: "x", handle: `${UNBROKEN.toLowerCase().slice(0, 30)}_${each}` })),
                },
              })),
            },
            ...base.reviews.persons.slice(1),
          ]
        : [],
    },
    improve: {
      ...base.improve,
      periods: Array.from({ length: 24 }, (_, index) => {
        const month = `${2025 + Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}`;
        return period("fsh-cards", index < 12 ? OLD : NEW, `${month}-01`, `${month}-28`, 70 + Math.round(dice(index + 3)() * 30), 100);
      }),
      versions: base.improve.versions.map((one) => ({ ...one, cards: one.cards * 1_204, why: one.why && `${one.why}. ${LONG_SUBJECT}` })),
      paused_sources: Array.from({ length: 12 }, (_, index) => ({ title: index === 0 ? LONG_SUBJECT : `Daily market chatter ${index}`, platform: "forum", contents: 20, since: "2026-11-17" })),
    },
    rulebooks: {
      ...base.rulebooks,
      "long-name": [{ title: LONG_SUBJECT, category: "trade_management", summary: LONG_CLAIM, updated_at: "2026-11-20", rules: Array.from({ length: 9 }, () => ({ rule: LONG_CLAIM, card_ids: [9, 40, 41] })) }],
    },
  };
}
