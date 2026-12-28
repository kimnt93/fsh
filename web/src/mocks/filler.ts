import type { CardKind, Category, EvidenceLevel } from "../contract/fsh";
import { dice, texts, type WorldCard, type WorldQuote } from "./world";

// More invented cards behind the ones written by hand, so that counts, searches and the graph have
// the size of a real store. Each pattern is one sentence with other numbers in it.

interface Pattern {
  kind: CardKind;
  category: Category;
  action: string;
  terms: string[];
  options: string[];
  subject: (x: string) => string;
  claim: (x: string) => string;
  quote: (x: string) => string;
}

const patterns: Pattern[] = [
  {
    kind: "rule",
    category: "trade_management",
    action: "EXIT",
    terms: ["trailing_stop", "trend_following"],
    options: ["5-day", "8-day", "15-day", "30-day", "50-day", "65-day", "100-day", "200-day"],
    subject: (x) => `Leave a trend when price closes below the ${x} average`,
    claim: (x) => `IF trend position AND price closes below the ${x} average THEN EXIT all`,
    quote: (x) => `The ${x} is my line. One close below it and I am out.`,
  },
  {
    kind: "rule",
    category: "risk_and_sizing",
    action: "SIZE",
    terms: ["position_size", "risk_per_trade"],
    options: ["0.25%", "0.5%", "0.75%", "1.25%", "1.5%", "2%", "2.5%", "3%"],
    subject: (x) => `Risk ${x} of the account on a trade`,
    claim: (x) => `IF opening any position THEN SIZE so that the loss at the stop is ${x} of equity`,
    quote: (x) => `For me it is ${x} a trade, whatever the setup looks like.`,
  },
  {
    kind: "observation",
    category: "market_dynamics",
    action: "NONE",
    terms: ["earnings", "gap_up"],
    options: ["5%", "8%", "10%", "12%", "15%", "18%", "25%", "30%"],
    subject: (x) => `Shares that gap up ${x} after earnings keep drifting`,
    claim: (x) => `share TENDS TO drift upward for a month WHEN it gaps up ${x} after earnings`,
    quote: (x) => `A gap of ${x} on earnings is not the end of the move, it is the start.`,
  },
  {
    kind: "observation",
    category: "market_dynamics",
    action: "NONE",
    terms: ["bond_yield", "interest_rate"],
    options: ["banks", "builders", "utilities", "insurers", "software makers", "retailers", "carmakers", "airlines"],
    subject: (x) => `What rising yields do to ${x}`,
    claim: (x) => `shares of ${x} TENDS TO lag the index WHEN bond yields rise for three months`,
    quote: (x) => `Look at ${x} whenever yields climb for a quarter: they fall behind every time.`,
  },
  {
    kind: "rule",
    category: "entry_and_execution",
    action: "LONG",
    terms: ["pullback", "ma_20"],
    options: ["two", "three", "four", "five", "six", "seven", "eight", "nine"],
    subject: (x) => `Buy a pullback of ${x} days in a rising stock`,
    claim: (x) => `IF rising stock AND ${x} lower closes in a row THEN LONG at the next open`,
    quote: (x) => `I wait for ${x} red days in a stock that is going up, then I buy.`,
  },
  {
    kind: "practice",
    category: "psychology_and_review",
    action: "NONE",
    terms: ["review", "trade_journal"],
    options: ["every evening", "every Friday", "every Sunday", "once a month", "after ten trades", "after each loss", "each quarter", "before a holiday"],
    subject: (x) => `Review your trades ${x}`,
    claim: (x) => `reviewing the trade_journal ${x} IMPROVES the next decisions`,
    quote: (x) => `I go through the journal ${x}. That is where the money is.`,
  },
  {
    kind: "setup",
    category: "setup_and_screening",
    action: "LONG",
    terms: ["volume_surge", "breakout"],
    options: ["three weeks", "four weeks", "five weeks", "six weeks", "eight weeks", "ten weeks", "three months", "half a year"],
    subject: (x) => `Buy the breakout from a base of ${x}`,
    claim: (x) => `IF stock moved sideways for ${x} AND it closes above the range on heavy volume THEN LONG`,
    quote: (x) => `A base of ${x}, then a close above it with volume. That is all I look for.`,
  },
  {
    kind: "metric",
    category: "research_method",
    action: "NONE",
    terms: ["win_rate", "trend_following"],
    options: ["1950s", "1960s", "1970s", "1980s", "1990s", "2000s", "2010s", "2020s"],
    subject: (x) => `How trend rules did in the ${x}`,
    claim: (x) => `trend_following on shares HAS win_rate = 41% ON the ${x}`,
    quote: (x) => `In the ${x} four trades in ten made money, and that was enough.`,
  },
  {
    kind: "rule",
    category: "risk_and_sizing",
    action: "SIZE",
    terms: ["position_size", "earnings"],
    options: ["a quarter", "a third", "half", "two thirds", "three quarters", "a fifth", "a tenth", "nothing"],
    subject: (x) => `Cut the position to ${x} before earnings`,
    claim: (x) => `IF earnings are due within two days THEN SIZE down to ${x} of the position`,
    quote: (x) => `Into the report I keep ${x}. A report is a coin toss with a story around it.`,
  },
  {
    kind: "observation",
    category: "market_dynamics",
    action: "NONE",
    terms: ["opening_range", "market_open"],
    options: ["Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "expiry days", "rate days", "days after a holiday"],
    subject: (x) => `The opening range on ${x}`,
    claim: (x) => `index TENDS TO leave its opening_range in the direction of the first hour WHEN it is one of the ${x}`,
    quote: (x) => `On ${x} the first hour tells you the day, more than on any other.`,
  },
  {
    kind: "mechanism",
    category: "market_dynamics",
    action: "NONE",
    terms: ["credit_cycle", "interest_rate"],
    options: ["small firms", "landlords", "shipping lines", "steel makers", "young banks", "hotel chains", "farm suppliers", "chip makers"],
    subject: (x) => `How higher rates reach ${x}`,
    claim: (x) => `higher interest_rate CAUSES weaker shares of ${x} BECAUSE their loans are renewed within two years`,
    quote: (x) => `Rates reach ${x} when their loans come up again, not on the day of the decision.`,
  },
  {
    kind: "rule",
    category: "entry_and_execution",
    action: "AVOID",
    terms: ["stop_loss", "breakout"],
    options: ["3%", "4%", "6%", "7%", "9%", "11%", "14%", "20%"],
    subject: (x) => `Skip a breakout when the stop is ${x} away`,
    claim: (x) => `IF breakout AND distance to the stop is above ${x} THEN AVOID the trade`,
    quote: (x) => `If the stop has to be ${x} away I let it go. There is always another one.`,
  },
  {
    kind: "practice",
    category: "psychology_and_review",
    action: "NONE",
    terms: ["losing_streak", "review"],
    options: ["a day", "two days", "three days", "a week", "ten days", "two weeks", "a month", "a season"],
    subject: (x) => `Take ${x} off after a losing streak`,
    claim: (x) => `a break of ${x} after a losing_streak IMPROVES the next ten trades`,
    quote: (x) => `After a bad run I take ${x} off. The market does not miss me.`,
  },
  {
    kind: "setup",
    category: "setup_and_screening",
    action: "LONG",
    terms: ["small_caps", "volume_surge"],
    options: ["double", "triple", "four times", "five times", "six times", "eight times", "ten times", "twelve times"],
    subject: (x) => `Small caps that trade ${x} their usual volume`,
    claim: (x) => `IF small cap trades ${x} its average volume AND closes near its high THEN LONG the next day`,
    quote: (x) => `Small company, ${x} the usual volume, close at the high. I am in the next morning.`,
  },
  {
    kind: "observation",
    category: "market_dynamics",
    action: "NONE",
    terms: ["new_orders", "earnings"],
    options: ["Spring", "Summer", "Autumn", "Winter", "Year-end", "Pre-holiday", "Mid-quarter", "Late-cycle"],
    subject: (x) => `${x} orders say little about the year`,
    claim: (x) => `${x.toLowerCase()} new_orders TENDS TO be revised WHEN the next report comes`,
    quote: (x) => `${x} orders get revised so often that I wait for the second print.`,
  },
];

const levels: EvidenceLevel[] = ["claimed", "claimed", "claimed", "anecdotal", "backtested"];

function pick<T>(from: readonly T[], roll: number): T {
  const found = from[Math.floor(roll * from.length)];
  if (found === undefined) {
    throw new Error("nothing to pick from");
  }
  return found;
}

/** `count` cards from the number `first` on; the same ones on every run. */
export function fillerCards(count: number, first: number, seed = 11): WorldCard[] {
  const roll = dice(seed);
  const named = texts.filter((text) => text.owner !== null);
  let quoteId = first * 100;
  return Array.from({ length: count }, (_, index): WorldCard => {
    const pattern = pick(patterns, (index % patterns.length) / patterns.length);
    const option = pattern.options[Math.floor(index / patterns.length) % pattern.options.length] ?? "";
    const day = (month: number, date: number) => `2026-${String(month).padStart(2, "0")}-${String(date).padStart(2, "0")}`;
    const stored = day(1 + Math.floor(roll() * 11), 1 + Math.floor(roll() * 28));
    const voices = 1 + Math.floor(roll() ** 2 * 4);
    const quotes = Array.from({ length: voices }, (_, voice): WorldQuote => {
      const text = pick(named, roll());
      const rejects = voice > 0 && roll() < 0.28;
      return {
        id: ++quoteId,
        person: text.owner,
        text: text.id,
        at: Math.floor(roll() * 2_400),
        quote: rejects ? "I have heard this one often. In my own records it does not hold." : pattern.quote(option),
        stance: rejects ? "disputes" : "supports",
        level: pick(levels, roll()),
        stored,
        settledBy: "proof",
      };
    });
    return {
      id: first + index,
      kind: pattern.kind,
      category: pattern.category,
      domain: "trading_strategy",
      subject: pattern.subject(option),
      claim: pattern.claim(option),
      action: pattern.action,
      horizon: "swing_weeks",
      level: quotes[0]?.level ?? "claimed",
      terms: pattern.terms,
      instruments: ["equities"],
      conditions: [],
      invalidation: null,
      created: stored,
      quotes,
    };
  });
}
