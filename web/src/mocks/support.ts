import type { CardKind, EvidenceLevel, Support } from "../contract/fsh";
import type { WorldCard, WorldContradiction, WorldQuote } from "./world";

// The support of a card, worked out as docs/support.md says, so that every number of the mock data
// adds up: each person counts once, on the side of the newest statement, with the strongest one there.

const WEIGHTS: Record<EvidenceLevel, number> = { anecdotal: 5, claimed: 10, backtested: 20, audited: 30 };

export function dayNumber(day: string): number {
  return Math.floor(Date.parse(day.slice(0, 10)) / 86_400_000);
}

export function ageShare(kind: CardKind, days: number): number {
  if (kind === "observation") {
    return days <= 90 ? 100 : days <= 365 ? 50 : 20;
  }
  if (kind === "rule" || kind === "setup" || kind === "practice") {
    return days <= 1_095 ? 100 : 50;
  }
  return 100;
}

export function weightOf(quote: WorldQuote, kind: CardKind, said: string, day: string): number {
  return Math.floor((WEIGHTS[quote.level] * ageShare(kind, dayNumber(day) - dayNumber(said))) / 100);
}

interface Voice {
  quote: WorldQuote;
  said: string;
  against: boolean;
  weight: number;
  through: number | null;
}

export interface Part {
  person: string | null;
  side: "for" | "against";
  level: EvidenceLevel;
  weight: number;
  through: number | null;
}

/** Whom a quote counts for: nobody is named until it is settled who speaks. */
export const speaker = (quote: WorldQuote): string | null => (quote.settledBy === "agent" ? null : quote.person);

const live = (quote: WorldQuote, day: string) =>
  quote.stored <= day && (quote.takenBack === undefined || quote.takenBack.at > day);

export type DayOf = (textId: string) => string;

export function parts(
  card: WorldCard,
  opposed: readonly { card: WorldCard; open: WorldContradiction }[],
  dayOf: DayOf,
  day: string,
): Part[] {
  const voices: Voice[] = card.quotes
    .filter((quote) => live(quote, day))
    .map((quote) => ({
      quote,
      said: dayOf(quote.text),
      against: quote.stance === "disputes",
      weight: weightOf(quote, card.kind, dayOf(quote.text), day),
      through: null,
    }));
  for (const { card: other, open } of opposed) {
    if (open.state === "open" && open.since <= day) {
      for (const quote of other.quotes.filter((one) => live(one, day) && one.stance === "supports")) {
        const said = dayOf(quote.text);
        voices.push({ quote, said, against: true, weight: weightOf(quote, other.kind, said, day), through: other.id });
      }
    }
  }
  const people = Map.groupBy(voices, (voice) => speaker(voice.quote));
  return [...people].map(([who, mine]) => {
    const newest = mine.reduce((a, b) => (b.said > a.said || (b.said === a.said && b.quote.id > a.quote.id) ? b : a));
    const strongest = mine
      .filter((voice) => voice.against === newest.against)
      .reduce((a, b) => (b.weight > a.weight ? b : a));
    return {
      person: who,
      side: newest.against ? ("against" as const) : ("for" as const),
      level: strongest.quote.level,
      weight: strongest.weight,
      through: strongest.through,
    };
  });
}

export function supportOf(counted: readonly Part[], anyLive: boolean): Support {
  const total = (side: Part["side"]) => counted.filter((part) => part.side === side);
  const sum = (some: Part[]) => some.reduce((all, part) => all + part.weight, 0);
  const [pro, contra] = [total("for"), total("against")];
  const [forSum, againstSum] = [sum(pro), sum(contra)];
  return {
    value: anyLive ? Math.floor((100 * (10 + forSum)) / (20 + forSum + againstSum)) : null,
    for: forSum,
    against: againstSum,
    people_for: pro.length,
    people_against: contra.length,
  };
}

export const hasLiveQuote = (card: WorldCard, day: string) => card.quotes.some((quote) => live(quote, day));
