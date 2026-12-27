import design from "../../design.json";
import type { CardKind, Category, EvidenceLevel, Relation, Stance } from "../contract/fsh";

// The invented store that all mock answers are worked out from: people, texts, cards with their
// quotes, links and contradictions. Every person, firm, show, text and quote here is made up. The
// addresses lie under `.example`, a name that leads nowhere.

export const NOW = new Date(design.now);
export const TODAY = design.now.slice(0, 10);

/** An invented address. Nothing in the design loads one; a quote only links to it. */
export function address(host: string, path = "/"): string {
  const url = new URL(path, `${"https"}://${host}.example`);
  return url.toString();
}

export interface WorldPerson {
  id: string;
  name: string;
  profession: string;
  affiliation: string | null;
  bio: string;
  relevance: string;
  accounts: { platform: string; handle: string; status: "confirmed" | "needs_review"; evidence: string }[];
}

const person = (
  id: string,
  name: string,
  profession: string,
  affiliation: string | null,
  bio: string,
  relevance: string,
  accounts: WorldPerson["accounts"],
): WorldPerson => ({ id, name, profession, affiliation, bio, relevance, accounts });

const own = (platform: string, handle: string, evidence = "their website links to this account") => ({
  platform,
  handle,
  status: "confirmed" as const,
  evidence,
});

export const people: WorldPerson[] = [
  person(
    "marit-solvang-reyes",
    "Marit Solvang-Reyes",
    "trader",
    "Northlight Capital",
    "Trades breakouts in growth stocks and holds them for weeks. Publishes a review of her trades each month.",
    "Publishes rules with the trades that she took on them.",
    [own("x", "maritbreaks"), own("youtube", "northlight-notes"), own("website", "solvangreyes.example")],
  ),
  person(
    "tobin-harkwell",
    "Tobin Harkwell",
    "portfolio_manager",
    "Harkwell & Dray",
    "Runs a long and short equity book. Hosts the show Second Close.",
    "Hosts a weekly show in which managers explain their process.",
    [own("podcast", "second-close"), own("bluesky", "tobinharkwell")],
  ),
  person(
    "ilse-verhoorn",
    "Ilse Verhoorn",
    "academic",
    "Delft Institute of Markets",
    "Studies how trends begin and end. Teaches empirical finance.",
    "Author of papers on momentum and on the cost of trading.",
    [
      own("orcid", "0099-0000-0000-0024", "the same ORCID iD in three papers"),
      { platform: "x", handle: "ilsev_markets", status: "needs_review", evidence: "same name and field, no link back" },
    ],
  ),
  person(
    "anselm-quarrie",
    "Anselm Quarrie",
    "economist",
    "Bank of Fennmark",
    "Writes on credit cycles and on how rates reach share prices.",
    "Speaks for a central bank on interest rates.",
    [own("website", "quarrie.example")],
  ),
  person(
    "leila-morvannes",
    "Leila Morvannes",
    "trader",
    null,
    "Trades index options on the day they expire. Known for strict loss limits.",
    "Explains her loss limits with numbers.",
    [own("youtube", "zero-days-left"), own("x", "morvannes0d")],
  ),
  person(
    "dov-castellane",
    "Dov Castellane",
    "researcher",
    "Tallgrass Quant",
    "Tests trading rules on forty years of prices and publishes the code.",
    "Publishes tests with their data and code.",
    [own("github", "tallgrass-dov"), own("substack", "tested-rules")],
  ),
  person(
    "sunniva-aldercroft",
    "Sunniva Aldercroft",
    "educator",
    "Openbell School",
    "Teaches position sizing and how to keep a trading journal.",
    "Teaches risk to beginners, with worked examples.",
    [own("youtube", "openbell-school")],
  ),
  person(
    "kofi-brantsworth",
    "Kofi Brantsworth",
    "analyst",
    "Meridian Street Research",
    "Covers semiconductor and machinery makers.",
    "Publishes estimates and compares them with what came.",
    [own("bluesky", "kofi-meridian")],
  ),
  person(
    "yusra-lindqvist",
    "Yusra Lindqvist",
    "author",
    null,
    "Wrote Slow Money, Fast Tape, a book about trading after a loss.",
    "Author of a book on the psychology of losing.",
    [own("website", "slowmoneyfasttape.example")],
  ),
  person(
    "pavel-ostrander-fay",
    "Pavel Ostrander-Fay",
    "strategist",
    "Kestrel Bond Partners",
    "Follows government bonds and what they say about shares.",
    "Writes a weekly letter on rates.",
    [own("substack", "the-long-end")],
  ),
  person(
    "noor-haddix",
    "Noor Haddix",
    "trader",
    null,
    "Trades small caps from the short side.",
    "Describes setups with entry and stop.",
    [own("x", "haddixshorts")],
  ),
  person(
    "emrys-tolland",
    "Emrys Tolland",
    "central_banker",
    "Bank of Fennmark",
    "Member of the rate committee.",
    "Gives speeches on policy that are published in full.",
    [own("website", "bankoffennmark.example")],
  ),
];

export interface WorldText {
  id: string;
  title: string;
  platform: string;
  type: "video" | "podcast" | "paper" | "article" | "post" | "book" | "speech";
  day: string;
  url: string;
  owner: string | null;
}

const text = (
  id: string,
  title: string,
  platform: string,
  type: WorldText["type"],
  day: string,
  owner: string | null,
): WorldText => ({ id, title, platform, type, day, url: address(platform, `/${id.split(":").at(-1) ?? id}`), owner });

export const texts: WorldText[] = [
  text("youtube:nl-041", "Selling into strength", "youtube", "video", "2025-06-15", "marit-solvang-reyes"),
  text("youtube:nl-057", "What I changed after a bad quarter", "youtube", "video", "2026-01-20", "marit-solvang-reyes"),
  text("podcast:sc-118", "Second Close 118: letting winners run", "podcast", "podcast", "2025-09-04", "tobin-harkwell"),
  text("podcast:sc-131", "Second Close 131: sizing when you are cold", "podcast", "podcast", "2026-03-12", "tobin-harkwell"),
  text("arxiv:mk-2291", "How long does a breakout last?", "arxiv", "paper", "2025-11-18", "ilse-verhoorn"),
  text("arxiv:mk-2410", "The cost of being early: entries in crowded trends", "arxiv", "paper", "2026-05-06", "ilse-verhoorn"),
  text("web:tr-ma-exits", "Forty years of moving-average exits, tested", "substack", "article", "2025-10-02", "dov-castellane"),
  text("web:tr-first-hour", "Is the first hour worth it?", "substack", "article", "2026-02-11", "dov-castellane"),
  text("youtube:zd-009", "My three limits for the day", "youtube", "video", "2025-12-08", "leila-morvannes"),
  text("youtube:ob-022", "One percent, and why not two", "youtube", "video", "2025-08-21", "sunniva-aldercroft"),
  text("book:slow-money", "Slow Money, Fast Tape", "book", "book", "2024-04-01", "yusra-lindqvist"),
  text("web:long-end-77", "The Long End 77: when bonds lead", "substack", "article", "2026-04-17", "pavel-ostrander-fay"),
  text("web:fennmark-0326", "Rates, credit and share prices", "website", "speech", "2026-03-26", "emrys-tolland"),
  text("web:quarrie-credit", "Credit turns before earnings do", "website", "article", "2025-07-09", "anselm-quarrie"),
  text("bluesky:km-441", "Post on order books at machinery makers", "bluesky", "post", "2026-06-30", "kofi-brantsworth"),
  text("x:hs-2207", "Thread on failed gaps", "x", "post", "2026-02-25", "noor-haddix"),
  text("web:forum-8812", "Do you hold breakouts over the weekend?", "forum", "post", "2026-08-14", null),
];

export interface WorldQuote {
  id: number;
  /** null: it is not settled who speaks. */
  person: string | null;
  handle?: string;
  text: string;
  at: number;
  quote: string;
  stance: Stance;
  level: EvidenceLevel;
  stored: string;
  takenBack?: { at: string; reason: string };
  settledBy: "proof" | "owner" | "agent";
}

export interface WorldCard {
  id: number;
  kind: CardKind;
  category: Category;
  domain: string;
  subject: string;
  claim: string;
  action: string;
  horizon: string;
  level: EvidenceLevel;
  terms: string[];
  instruments: string[];
  conditions: string[];
  invalidation: string | null;
  created: string;
  quotes: WorldQuote[];
}

let quoteNumber = 800;

const q = (
  person: string | null,
  textId: string,
  at: number,
  quote: string,
  level: EvidenceLevel,
  stored: string,
  more: Partial<WorldQuote> = {},
): WorldQuote => ({
  id: ++quoteNumber,
  person,
  text: textId,
  at,
  quote,
  stance: "supports",
  level,
  stored,
  settledBy: "proof",
  ...more,
});

type CardInput = Omit<WorldCard, "domain" | "horizon" | "invalidation" | "conditions" | "created" | "instruments"> &
  Partial<WorldCard>;

const card = (input: CardInput): WorldCard => ({
  domain: "trading_strategy",
  horizon: "swing_weeks",
  invalidation: null,
  conditions: [],
  instruments: ["equities"],
  created: input.quotes[0]?.stored ?? TODAY,
  ...input,
});

const against = { stance: "disputes" as const };

export const cards: WorldCard[] = [
  card({
    id: 40,
    kind: "rule",
    category: "trade_management",
    subject: "Sell part of a breakout early, trail the rest with the ten-day average",
    claim:
      "IF breakout position AND 3-5 days since entry THEN EXIT_PARTIAL 1/4-1/3 of position THEN EXIT remainder UNTIL first tf_daily close below ma_10",
    action: "EXIT_PARTIAL",
    level: "backtested",
    terms: ["breakout", "partial_profit", "trailing_stop", "ma_10"],
    conditions: ["position entered on a breakout", "3 to 5 trading days since entry"],
    invalidation: "The stock closes back below the breakout level before day three.",
    quotes: [
      q(
        "marit-solvang-reyes",
        "youtube:nl-041",
        412,
        "Once it's up for three, four days after the breakout I sell a third, a quarter maybe, and the rest I just trail with the ten-day.",
        "claimed",
        "2026-01-12",
      ),
      q(
        "dov-castellane",
        "web:tr-ma-exits",
        0,
        "Taking a third off after day four and trailing the remainder on the ten-day average kept 81 percent of the gain of holding, with half the drawdown.",
        "backtested",
        "2026-02-03",
      ),
      q(
        "tobin-harkwell",
        "podcast:sc-118",
        1935,
        "I have run it both ways for years. Selling the first piece early costs me money, every single year.",
        "anecdotal",
        "2026-04-22",
        against,
      ),
      q(
        null,
        "web:forum-8812",
        0,
        "Same here, a third off on day four and then the 10 day. Lets me sleep over the weekend.",
        "anecdotal",
        "2026-08-15",
        { handle: "tapewatcher_2", settledBy: "agent" },
      ),
      q(
        "marit-solvang-reyes",
        "youtube:nl-057",
        248,
        "After last quarter I take the first part off sooner, on day three, not day five.",
        "claimed",
        "2026-06-18",
      ),
      q(
        "sunniva-aldercroft",
        "youtube:ob-022",
        1104,
        "And here you sell a third, that is just to show you the calculation, not when to sell.",
        "claimed",
        "2026-03-02",
        { takenBack: { at: "2026-03-09", reason: "it explains a calculation, not a rule" } },
      ),
    ],
  }),
  card({
    id: 41,
    kind: "rule",
    category: "trade_management",
    subject: "Hold the whole breakout position until the trend ends",
    claim: "IF breakout position AND price above ma_20 THEN HOLD full position UNTIL first tf_daily close below ma_20",
    action: "HOLD",
    level: "claimed",
    terms: ["breakout", "ma_20", "trend_following"],
    conditions: ["position entered on a breakout"],
    quotes: [
      q(
        "tobin-harkwell",
        "podcast:sc-118",
        1980,
        "The whole position stays on until the twenty-day breaks. The big ones pay for everything.",
        "claimed",
        "2026-04-22",
      ),
      q(
        "ilse-verhoorn",
        "arxiv:mk-2291",
        14,
        "Positions held in full until a close below the 20-day average captured a median of 62 percent of the move.",
        "backtested",
        "2026-05-20",
      ),
    ],
  }),
  card({
    id: 42,
    kind: "rule",
    category: "risk_and_sizing",
    domain: "risk_management",
    subject: "Risk at most one percent of the account on one trade",
    claim: "IF opening any position THEN SIZE so that the loss at the stop is at most 1% of equity",
    action: "SIZE",
    level: "claimed",
    terms: ["position_size", "risk_per_trade", "stop_loss"],
    quotes: [
      q(
        "sunniva-aldercroft",
        "youtube:ob-022",
        95,
        "One percent. If the stop is hit you lose one percent of the account, and tomorrow you are still in business.",
        "claimed",
        "2025-12-04",
      ),
      q(
        "leila-morvannes",
        "youtube:zd-009",
        321,
        "No trade may cost me more than one percent. That is the first of the three limits.",
        "claimed",
        "2026-01-15",
      ),
      q(
        "marit-solvang-reyes",
        "youtube:nl-057",
        655,
        "I went back to one percent a trade, and I should never have left it.",
        "claimed",
        "2026-02-01",
      ),
      q(
        "yusra-lindqvist",
        "book:slow-money",
        88,
        "The trader who risks one percent can be wrong twenty times and still have a career.",
        "claimed",
        "2026-02-19",
      ),
    ],
  }),
  card({
    id: 43,
    kind: "rule",
    category: "risk_and_sizing",
    domain: "risk_management",
    subject: "Cut size in half after three losses in a row",
    claim: "IF 3 losing trades in a row THEN SIZE down to 50% of normal UNTIL 2 winning trades in a row",
    action: "SIZE",
    level: "claimed",
    terms: ["position_size", "losing_streak"],
    quotes: [
      q(
        "tobin-harkwell",
        "podcast:sc-131",
        740,
        "Three in a row and I trade half size. Two good ones and I go back. It is a rule, so I don't have to think.",
        "claimed",
        "2026-03-20",
      ),
      q(
        "leila-morvannes",
        "youtube:zd-009",
        702,
        "After three losers I halve it. Always.",
        "claimed",
        "2026-03-21",
      ),
      q(
        "dov-castellane",
        "web:tr-first-hour",
        0,
        "Halving size after three losses did nothing for the return in our sample: losses do not come in runs more often than chance would have it.",
        "backtested",
        "2026-05-02",
        against,
      ),
    ],
  }),
  card({
    id: 44,
    kind: "observation",
    category: "market_dynamics",
    domain: "market_microstructure",
    subject: "Breakouts on heavy volume last longer",
    claim: "breakout TENDS TO keep rising for 20 days WHEN volume on the breakout day is twice its average",
    action: "NONE",
    level: "backtested",
    terms: ["breakout", "volume_surge"],
    quotes: [
      q(
        "ilse-verhoorn",
        "arxiv:mk-2291",
        8,
        "Breakouts with at least twice the average volume had a median life of 23 days, against 9 days for the rest.",
        "backtested",
        "2026-05-20",
      ),
      q(
        "marit-solvang-reyes",
        "youtube:nl-041",
        130,
        "I want to see volume. Without it I don't touch it.",
        "claimed",
        "2026-01-12",
      ),
    ],
  }),
  card({
    id: 45,
    kind: "rule",
    category: "entry_and_execution",
    subject: "Stay out of the first fifteen minutes",
    claim: "IF market open AND less than 15 minutes since open THEN AVOID new positions",
    action: "AVOID",
    horizon: "intraday",
    level: "claimed",
    terms: ["opening_range", "market_open"],
    quotes: [
      q(
        "leila-morvannes",
        "youtube:zd-009",
        512,
        "I sit on my hands for fifteen minutes. The first move is a lie more often than not.",
        "claimed",
        "2026-01-15",
      ),
      q(
        "dov-castellane",
        "web:tr-first-hour",
        0,
        "Entries in the first quarter of an hour paid 0.08 percent less per trade than the same entries half an hour later.",
        "backtested",
        "2026-02-27",
      ),
    ],
  }),
  card({
    id: 46,
    kind: "mechanism",
    category: "market_dynamics",
    domain: "macro_economics",
    subject: "Why tighter credit reaches share prices before earnings do",
    claim:
      "tighter credit CAUSES lower share prices two to three quarters before lower earnings BECAUSE lenders cut the credit lines of weak firms first",
    action: "NONE",
    horizon: "position",
    level: "claimed",
    terms: ["credit_cycle", "interest_rate"],
    instruments: ["indices"],
    quotes: [
      q(
        "anselm-quarrie",
        "web:quarrie-credit",
        0,
        "Credit turns two or three quarters before earnings do. Lenders see the weak borrower first, and shareholders read the lender.",
        "claimed",
        "2025-12-10",
      ),
      q(
        "emrys-tolland",
        "web:fennmark-0326",
        0,
        "The tightening of credit lines came first, share prices followed, and earnings were the last to tell us.",
        "claimed",
        "2026-04-08",
      ),
    ],
  }),
  card({
    id: 47,
    kind: "observation",
    category: "market_dynamics",
    domain: "fixed_income",
    subject: "Long bonds turn before shares do",
    claim: "share index TENDS TO fall within 30 days WHEN long bond yields rise by half a point in a month",
    action: "NONE",
    horizon: "position",
    level: "claimed",
    terms: ["bond_yield", "interest_rate"],
    instruments: ["indices", "bonds"],
    quotes: [
      q(
        "pavel-ostrander-fay",
        "web:long-end-77",
        0,
        "Half a point in a month on the long end, and the index gives way within weeks. We have seen it five times out of seven.",
        "claimed",
        "2026-04-30",
      ),
    ],
  }),
  card({
    id: 48,
    kind: "setup",
    category: "setup_and_screening",
    subject: "Short a gap that fails to hold its opening price",
    claim: "IF small cap gaps up more than 20% AND price falls below the opening price THEN SHORT with stop above the high of the day",
    action: "SHORT",
    horizon: "intraday",
    level: "anecdotal",
    terms: ["gap_up", "small_caps", "stop_loss"],
    instruments: ["small_caps"],
    quotes: [
      q(
        "noor-haddix",
        "x:hs-2207",
        0,
        "Gap of 20 or more, loses the open, I'm short. Stop over the high, no discussion.",
        "anecdotal",
        "2026-03-01",
      ),
    ],
  }),
  card({
    id: 49,
    kind: "practice",
    category: "psychology_and_review",
    domain: "psychology",
    subject: "Write down the reason before the trade, not after",
    claim: "writing the reason for a trade before the entry IMPROVES the review of losing trades FOR new traders",
    action: "NONE",
    horizon: "n/a",
    level: "claimed",
    terms: ["trade_journal", "review"],
    instruments: ["any"],
    quotes: [
      q(
        "yusra-lindqvist",
        "book:slow-money",
        143,
        "Write the reason down before you buy. Afterwards you will only write an excuse.",
        "claimed",
        "2026-02-19",
      ),
      q(
        "sunniva-aldercroft",
        "youtube:ob-022",
        1320,
        "The journal comes first, then the order. Not the other way round.",
        "claimed",
        "2026-03-02",
      ),
    ],
  }),
  card({
    id: 50,
    kind: "rule",
    category: "psychology_and_review",
    domain: "psychology",
    subject: "Stop for the day after losing two percent",
    claim: "IF loss of the day reaches 2% of equity THEN EXIT all positions THEN AVOID new trades UNTIL the next day",
    action: "EXIT",
    horizon: "intraday",
    level: "claimed",
    terms: ["daily_loss_limit"],
    instruments: ["options", "futures"],
    quotes: [
      q(
        "leila-morvannes",
        "youtube:zd-009",
        455,
        "Two percent down on the day and the screen goes dark. That is the second limit.",
        "claimed",
        "2026-01-15",
      ),
    ],
  }),
  card({
    id: 51,
    kind: "definition",
    category: "concept",
    subject: "What counts as a breakout",
    claim: "breakout IS a close above the highest price of the last 50 days on more than average volume",
    action: "NONE",
    horizon: "n/a",
    level: "claimed",
    terms: ["breakout", "volume_surge"],
    instruments: ["any"],
    quotes: [
      q(
        "ilse-verhoorn",
        "arxiv:mk-2291",
        3,
        "We call a breakout the first close above the highest price of the preceding 50 days, on volume above its average.",
        "claimed",
        "2026-05-20",
      ),
      q(
        "dov-castellane",
        "web:tr-ma-exits",
        0,
        "A breakout here is a close above the 50-day high.",
        "claimed",
        "2026-02-03",
      ),
    ],
  }),
  card({
    id: 52,
    kind: "metric",
    category: "research_method",
    domain: "quant_research",
    subject: "How often a breakout works",
    claim: "breakout of a 50-day high HAS win_rate = 38% ON 11,204 trades from 1984 to 2024",
    action: "NONE",
    horizon: "n/a",
    level: "backtested",
    terms: ["breakout", "win_rate"],
    quotes: [
      q(
        "dov-castellane",
        "web:tr-ma-exits",
        0,
        "Of 11,204 breakouts between 1984 and 2024, 38 percent ended with a gain.",
        "backtested",
        "2026-02-03",
      ),
    ],
  }),
  card({
    id: 53,
    kind: "observation",
    category: "market_dynamics",
    domain: "stock_market",
    subject: "Order books at machinery makers turn before their shares",
    claim: "machinery shares TENDS TO turn down within two quarters WHEN new orders fall below shipments",
    action: "NONE",
    horizon: "position",
    level: "claimed",
    terms: ["new_orders", "earnings"],
    quotes: [
      q(
        "kofi-brantsworth",
        "bluesky:km-441",
        0,
        "New orders below shipments for the second month. The shares have never liked that for longer than half a year.",
        "claimed",
        "2026-07-02",
      ),
    ],
  }),
  card({
    id: 54,
    kind: "rule",
    category: "entry_and_execution",
    subject: "Add to a winner when it holds the twenty-day average",
    claim: "IF breakout position AND pullback holds ma_20 on lighter volume THEN ADD to the position",
    action: "ADD",
    level: "claimed",
    terms: ["breakout", "ma_20", "pullback"],
    quotes: [
      q(
        "marit-solvang-reyes",
        "youtube:nl-041",
        980,
        "If it comes back to the twenty-day and nobody is selling, I add.",
        "claimed",
        "2026-01-12",
      ),
      q(
        "ilse-verhoorn",
        "arxiv:mk-2410",
        11,
        "Adding on a pullback in a crowded trend lowered the return by 1.4 percent a year after costs.",
        "backtested",
        "2026-05-28",
        against,
      ),
    ],
  }),
  card({
    id: 55,
    kind: "rule",
    category: "trade_management",
    subject: "Do not take a losing breakout into the night",
    claim: "IF breakout position AND loss at the close of day one THEN EXIT all",
    action: "EXIT",
    level: "claimed",
    terms: ["breakout", "stop_loss"],
    quotes: [
      q(
        "marit-solvang-reyes",
        "youtube:nl-041",
        1220,
        "If it closes red on the first day, it goes. I don't take losers home.",
        "claimed",
        "2026-01-12",
      ),
    ],
  }),
];

export interface WorldLink {
  from: number;
  to: number;
  relation: Relation;
  rationale: string;
}

export const links: WorldLink[] = [
  { from: 40, to: 41, relation: "contradicts", rationale: "one sells a part after days, the other holds all of it" },
  { from: 40, to: 54, relation: "related", rationale: "both manage an open breakout" },
  { from: 40, to: 51, relation: "prerequisite", rationale: "the rule needs the definition" },
  { from: 55, to: 40, relation: "refines", rationale: "says what happens before day three" },
  { from: 42, to: 43, relation: "related", rationale: "both set the size" },
  { from: 42, to: 50, relation: "related", rationale: "a limit for the trade, a limit for the day" },
  { from: 44, to: 51, relation: "related", rationale: "both speak of volume on the breakout day" },
  { from: 46, to: 47, relation: "contradicts", rationale: "one says quarters, the other weeks" },
  { from: 52, to: 51, relation: "prerequisite", rationale: "the number is counted by this definition" },
];

export interface WorldContradiction {
  id: number;
  a: number;
  b: number;
  state: "open" | "explained";
  since: string;
  reason: string;
  whenA: string | null;
  whenB: string | null;
}

export const contradictions: WorldContradiction[] = [
  {
    id: 7,
    a: 40,
    b: 41,
    state: "open",
    since: "2026-11-12",
    reason: "One sells a third after three to five days, the other keeps the whole position until the trend ends.",
    whenA: null,
    whenB: null,
  },
  {
    id: 4,
    a: 46,
    b: 47,
    state: "explained",
    since: "2026-05-03",
    reason: "They speak of two kinds of trouble.",
    whenA: "when banks cut credit lines",
    whenB: "when yields jump within a month",
  },
];

export const termLabels: Record<string, string> = {
  breakout: "breakout",
  partial_profit: "partial profit",
  trailing_stop: "trailing stop",
  ma_10: "10-day moving average",
  ma_20: "20-day moving average",
  trend_following: "trend following",
  position_size: "position size",
  risk_per_trade: "risk per trade",
  stop_loss: "stop loss",
  losing_streak: "losing streak",
  volume_surge: "volume surge",
  opening_range: "opening range",
  market_open: "market open",
  credit_cycle: "credit cycle",
  interest_rate: "interest rate",
  bond_yield: "bond yield",
  gap_up: "gap up",
  small_caps: "small caps",
  trade_journal: "trade journal",
  review: "review",
  daily_loss_limit: "daily loss limit",
  win_rate: "win rate",
  new_orders: "new orders",
  earnings: "earnings",
  pullback: "pullback",
};

/** Seeded, so that every run draws the same (mulberry32). */
export function dice(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4_294_967_296;
  };
}
