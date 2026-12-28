import type { CardLink, CardWhy, Contradiction, SupportPart, Timeline, Why } from "../../contract/fsh";
import {
  Badge,
  Balance,
  BalanceSheet,
  Button,
  Claim,
  Columns,
  Disclosure,
  Facts,
  List,
  ListRow,
  MonthChart,
  Notice,
  Quote,
  Screen,
  Section,
  Stack,
  Table,
  Text,
  TextLink,
  Tint,
} from "../../primitives";
import { EVIDENCE, capital, claimLines, count, day, kindName, monthName, people, placeOf, plain, some } from "../format";
import type { Load } from "../load";
import { paths } from "../paths";
import { Loaded, WhoLink } from "../shared";

export interface CardData {
  card: CardWhy;
  timeline: Timeline;
  contradictions: Contradiction[];
}

export interface CardProps {
  id: number;
  load: Load<CardData>;
  onRetry: () => void;
  /** The search that led here. */
  back: string;
  /** How many quotes are on the screen. */
  quotes: number;
  onMoreQuotes: () => void;
}

export function CardView({ id, load, onRetry, back, quotes, onMoreQuotes }: CardProps) {
  const way = { label: "Search", to: back };
  if (load.status !== "ready") {
    const missing = load.status === "error" && load.problem.code === "NOT_FOUND";
    return (
      <Screen title={`Card ${id}`} back={way}>
        {missing ? (
          <Notice title="There is no card with this number">
            <Text>It may have been a typing error, or the card was in another store.</Text>
            <TextLink to={paths.search()} label="Search the store" />
          </Notice>
        ) : (
          <Loaded what="The card" load={load} onRetry={onRetry}>
            {() => null}
          </Loaded>
        )}
      </Screen>
    );
  }
  const { card, timeline, contradictions } = load.data;
  const open = contradictions.filter((one) => one.state === "open");
  return (
    <Screen
      title={card.subject}
      back={way}
      kicker={`${kindName(card.kind)} · ${plain(card.category)} · card ${card.id}`}
      aside={<TextLink to={paths.graph(`card:${card.id}`)} label="Show in the graph" />}
    >
      {card.status === "suspended" ? (
        <Notice title="This card is suspended">
          <Text>All its quotes were taken back, so nothing speaks for it any more. It is not found by a search. A new quote brings it back.</Text>
        </Notice>
      ) : null}
      <Columns
        first={<ClaimPart card={card} />}
        main={
          <>
            <Quotes card={card} shown={quotes} onMore={onMoreQuotes} />
            <Months timeline={timeline} />
            <Links id={card.id} links={card.links.filter((link) => link.relation !== "contradicts")} />
          </>
        }
        side={
          <>
            <SupportPartView card={card} />
            {contradictions.length > 0 ? <Contradictions id={card.id} all={contradictions} open={open.length} /> : null}
          </>
        }
      />
    </Screen>
  );
}

function ClaimPart({ card }: { card: CardWhy }) {
  const facts = [
    card.invalidation ? { label: "Wrong when", value: card.invalidation } : null,
    card.conditions.length > 0 ? { label: "Holds when", value: card.conditions.join("; ") } : null,
    card.instruments.length > 0 ? { label: "For", value: card.instruments.map(plain).join(", ") } : null,
    card.horizon ? { label: "Horizon", value: plain(card.horizon) } : null,
    card.terms.length > 0
      ? {
          label: "Terms",
          value: (
            <Stack direction="row" gap={2} wrap>
              {card.terms.map((term) => (
                <TextLink key={term} to={paths.graph(`term:${term}`)} label={plain(term)} />
              ))}
            </Stack>
          ),
        }
      : null,
  ].filter((fact) => fact !== null);
  return (
    <Section title="The claim">
      <Claim lines={claimLines(card.claim)} size="large" />
      <Facts items={facts} />
    </Section>
  );
}

const partName = (part: SupportPart) => part.person?.name ?? "Voices not settled yet";

function SupportPartView({ card }: { card: CardWhy }) {
  const { support, parts } = card;
  return (
    <Section title="Support" note={support.value === null ? undefined : people(support)}>
      <BalanceSheet
        value={support.value}
        parts={parts.map((part, index) => ({ key: `${partName(part)} ${index}`, side: part.side, weight: part.weight, label: partName(part) }))}
      />
      <Disclosure label="How this number comes about" open={parts.length > 0 && parts.length <= 8}>
        <Stack gap={3}>
          <List label="Who counts how much">
            {parts.map((part, index) => (
              <ListRow
                key={index}
                title={partName(part)}
                to={part.person ? paths.person(part.person.id) : undefined}
                trailing={<Badge label={`${part.weight} ${part.side}`} tone={part.side} />}
              >
                <Text variant="small" tone="muted">
                  {[part.evidence_level, part.through_card === null ? null : `through card ${part.through_card}, which says the opposite`, part.person === null ? "together they count once" : null].filter(Boolean).join(" · ")}
                </Text>
              </ListRow>
            ))}
          </List>
          <Text variant="small" tone="muted">
            {`100 × (10 + ${support.for}) ÷ (20 + ${support.for} + ${support.against}) = ${support.value ?? "–"}. Each person counts once, with the strongest statement on the side of the newest one: ${EVIDENCE.map((one) => `${one.level} ${one.weight}`).join(", ")}; less when it is old.`}
          </Text>
        </Stack>
      </Disclosure>
    </Section>
  );
}

function Quotes({ card, shown, onMore }: { card: CardWhy; shown: number; onMore: () => void }) {
  const { why } = card;
  // Of the quotes in this list; `stats` counts only what speaks for the card.
  const people = new Set(why.flatMap((one) => one.person.id ?? [])).size;
  const texts = new Set(why.map((one) => one.content_id)).size;
  return (
    <Section title={some(why.length, "quote")} note={`${some(people, "person", "people")} in ${some(texts, "text")}, the newest first`}>
      <List label="Quotes">
        {why.slice(0, shown).map((one) => (
          <QuoteRow key={one.citation_id} why={one} />
        ))}
      </List>
      {why.length > shown ? <Button label={`Show ${why.length - shown} more`} variant="secondary" onPress={onMore} /> : null}
    </Section>
  );
}

function QuoteRow({ why }: { why: Why }) {
  const { counts, person } = why;
  const place = placeOf(why.place);
  const title = why.title ?? "A text without a title";
  const about = [
    ...(counts === null
      ? ["counts nothing"]
      : [
          counts.evidence_level,
          counts.side === null ? "counts nothing" : `weighs ${counts.weight}`,
          counts.age_share < 100 ? `${counts.age_share} % because it is old` : null,
        ]),
    why.quote_verified ? null : "not found word for word in the text",
  ].filter(Boolean);
  return (
    <ListRow
      title={
        <Stack direction="row" gap={2} align="baseline" wrap>
          <WhoLink person={person} />
          {person.id === null ? <Badge label="not settled who this is" tone="mark" /> : null}
        </Stack>
      }
      trailing={why.taken_back ? <Badge label="Taken back" tone="outline" /> : <Badge label={why.stance === "supports" ? "for" : "against"} tone={why.stance === "supports" ? "for" : "against"} />}
    >
      <Stack gap={2}>
        {why.quote === "" ? <Text tone="muted">The words of this page stay hidden.</Text> : <Quote struck={why.taken_back !== null}>{why.quote}</Quote>}
        <Stack direction="row" gap={2} align="baseline" wrap>
          <TextLink source={why.link} label={place ? `${title}, ${place}` : title} />
          <Text variant="small">{day(why.day_said)}</Text>
        </Stack>
        <Text variant="small" tone="muted">
          {why.taken_back ? `Taken back on ${day(why.taken_back.at)}${why.taken_back.reason ? `: ${why.taken_back.reason}` : ""}` : about.join(" · ")}
        </Text>
      </Stack>
    </ListRow>
  );
}

function Months({ timeline }: { timeline: Timeline }) {
  const { months } = timeline;
  const busy = months.filter((month) => month.for + month.against > 0);
  if (months.length === 0) {
    return null;
  }
  return (
    <Section title="Month by month" note="the support at the end of each month, and the quotes that were stored in it">
      <MonthChart
        label="Support by month"
        points={months.map((month) => ({ ...month, label: monthName(month.month) }))}
      />
      <Disclosure label="The same as a table">
        <Table
          label="Months with new quotes"
          columns={[{ label: "Month" }, { label: "For", number: true }, { label: "Against", number: true }, { label: "Support after it", number: true }]}
          rows={busy.map((month) => ({ id: month.month, cells: [monthName(month.month), count(month.for), count(month.against), month.support ?? "–"] }))}
        />
      </Disclosure>
    </Section>
  );
}

function Contradictions({ id, all, open }: { id: number; all: Contradiction[]; open: number }) {
  return (
    <Section title={some(all.length, "contradiction")} note={open === 0 ? "all explained" : `${open} open: whoever says the other one counts against this one`}>
      <Stack gap={4}>
        {all.map((one) => {
          const [other, here, there] = one.a.id === id ? [one.b, one.when_a, one.when_b] : [one.a, one.when_b, one.when_a];
          return (
            <Tint key={one.id} tone={one.state === "open" ? "against" : "plain"}>
              <Stack direction="row" gap={2} justify="between" align="center" wrap>
                <Text weight="bold">{one.state === "open" ? `Open for ${some(one.days, "day")}` : "Both are right"}</Text>
                <Balance value={other.support.value} />
              </Stack>
              <Claim lines={claimLines(other.claim)} />
              <Text variant="small">{one.reason}</Text>
              {one.state === "explained" ? (
                <Facts
                  items={[
                    { label: "This one", value: here ?? "–" },
                    { label: "The other", value: there ?? "–" },
                  ]}
                />
              ) : null}
              <Stack direction="row" gap={4} wrap>
                <TextLink to={paths.card(other.id)} label={`Open card ${other.id}`} />
                {one.state === "open" ? <TextLink to={paths.review("contradictions", one.id)} label="Judge it" /> : null}
              </Stack>
            </Tint>
          );
        })}
      </Stack>
    </Section>
  );
}

// How the other card stands to this one: when the link starts at the other one, and when it starts here.
const RELATIONS: Record<CardLink["relation"], [string, string]> = {
  related: ["Related to", "Related to"],
  contradicts: ["Says the opposite of", "Says the opposite of"],
  refines: ["A closer version of", "Made more precise by"],
  prerequisite: ["Needed for", "Needs"],
  example_of: ["An example of", "Has the example"],
};

function Links({ id, links }: { id: number; links: CardLink[] }) {
  return (
    <Section title="Linked cards">
      {links.length === 0 ? (
        <Text tone="muted">No other card is linked to this one yet.</Text>
      ) : (
        <List label="Linked cards">
          {links.map((link) => (
            <ListRow
              key={`${link.from_card} ${link.to_card} ${link.relation}`}
              title={link.other.subject}
              to={paths.card(link.other.id)}
              trailing={<Balance value={link.other.support.value} />}
            >
              <Text variant="small" tone="muted">
                {`${RELATIONS[link.relation][link.from_card === id ? 1 : 0]} this${link.rationale ? `. ${capital(link.rationale)}` : ""}`}
              </Text>
            </ListRow>
          ))}
        </List>
      )}
    </Section>
  );
}
