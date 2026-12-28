import type { Graph, Mention, Person, PersonCard, PersonCards, PersonReview, Rulebook, Timeline } from "../../contract/fsh";
import {
  Badge,
  Balance,
  Button,
  Columns,
  Command,
  Disclosure,
  List,
  ListRow,
  MonthChart,
  Notice,
  Screen,
  SearchField,
  Section,
  Split,
  Stack,
  Table,
  Text,
  TextLink,
  Tint,
} from "../../primitives";
import { capital, count, day, monthName, plain, some, word } from "../format";
import type { Load } from "../load";
import { paths } from "../paths";
import { Loaded } from "../shared";
import { byWeight, filterPeople, others, type Row } from "./state";

export interface PersonData {
  person: Person;
  cards: PersonCards;
  rulebooks: Rulebook[];
  around: Graph;
  timeline: Timeline;
  /** The open questions in which this person is a candidate. */
  questions: PersonReview[];
}

export interface PeopleProps {
  people: Load<Row[]>;
  onRetryPeople: () => void;
  /** What is typed over the list. */
  filter: string;
  onFilter: (text: string) => void;
  /** How many rows of the list are on the screen. */
  shown: number;
  onMore: () => void;
  /** Who is open; null: the list alone. */
  id: string | null;
  person: Load<PersonData>;
  onRetryPerson: () => void;
}

export function PeopleView(props: PeopleProps) {
  const { people, id } = props;
  if (id === null) {
    return (
      <Screen title="People" lead="Whose claims are in the store, and what each one says.">
        <Loaded what="The list of people" load={people} onRetry={props.onRetryPeople} rows={8}>
          {(rows) => (rows.length === 0 ? <NoPeople /> : <PeopleTable {...props} rows={rows} />)}
        </Loaded>
      </Screen>
    );
  }
  return (
    <Split
      showing="detail"
      list={
        <Loaded what="The list of people" load={people} onRetry={props.onRetryPeople} rows={8}>
          {(rows) => <SideList {...props} rows={rows} />}
        </Loaded>
      }
      detail={<PersonDetail id={id} load={props.person} onRetry={props.onRetryPerson} />}
    />
  );
}

const work = (row: { profession: string; affiliation: string | null }) => [capital(plain(row.profession)), row.affiliation].filter(Boolean).join(", ");

function NoPeople() {
  return (
    <Notice title="Nobody is in the store yet">
      <Text>Name one person whose rules you want to know. Any page of theirs is enough.</Text>
      <Command>fsh explore add PROFILE-URL --person</Command>
    </Notice>
  );
}

function NobodyFound({ text }: { text: string }) {
  return <Text tone="muted">{`Nobody here matches “${text}”.`}</Text>;
}

function PeopleTable({ rows, filter, onFilter, shown, onMore }: PeopleProps & { rows: Row[] }) {
  const found = byWeight(filterPeople(rows, filter));
  return (
    <Stack gap={4}>
      <SearchField label={`Find one of ${count(rows.length)} people`} placeholder={`Find one of ${count(rows.length)} by name, work or firm`} value={filter} onChange={onFilter} />
      <Text variant="small" tone="muted" announce>
        {filter.trim() === "" ? some(rows.length, "person", "people") : `${count(found.length)} of ${some(rows.length, "person", "people")}`}
      </Text>
      {found.length === 0 ? (
        <NobodyFound text={filter} />
      ) : (
        <Table
          label="People"
          columns={[{ label: "Name" }, { label: "Work" }, { label: "Cards", number: true }, { label: "Own texts", number: true }, { label: "Waits for you" }]}
          rows={found.slice(0, shown).map((row) => ({
            id: row.id,
            cells: [
              <TextLink key="name" to={paths.person(row.id)} label={row.canonical_name} weight="bold" />,
              work(row),
              count(row.cards),
              count(row.appearances),
              row.questions > 0 ? <Badge key="questions" label={some(row.questions, "question")} tone="mark" /> : null,
            ],
          }))}
        />
      )}
      {found.length > shown ? <Button label={`Show ${Math.min(50, found.length - shown)} more`} variant="secondary" onPress={onMore} /> : null}
    </Stack>
  );
}

function SideList({ rows, filter, onFilter, shown, onMore, id }: PeopleProps & { rows: Row[] }) {
  const found = byWeight(filterPeople(rows, filter));
  return (
    <Stack gap={3}>
      <TextLink to={paths.people} label={`All ${count(rows.length)} people`} />
      <SearchField label="Find a person" placeholder="Find a person" value={filter} onChange={onFilter} />
      {found.length === 0 ? <NobodyFound text={filter} /> : null}
      <List label="People">
        {found.slice(0, shown).map((row) => (
          <ListRow key={row.id} title={row.canonical_name} to={paths.person(row.id)} current={row.id === id}>
            <Text variant="small" tone="muted" lines={2}>
              {`${capital(plain(row.profession))}, ${some(row.cards, "card")}`}
            </Text>
            {row.questions > 0 ? (
              <Stack direction="row">
                <Badge label={some(row.questions, "question")} tone="mark" />
              </Stack>
            ) : null}
          </ListRow>
        ))}
      </List>
      {found.length > shown ? <Button label="Show more" variant="secondary" onPress={onMore} /> : null}
    </Stack>
  );
}

function PersonDetail({ id, load, onRetry }: { id: string; load: Load<PersonData>; onRetry: () => void }) {
  const back = { label: "All people", to: paths.people };
  if (load.status !== "ready") {
    return (
      <Screen title="Person" back={back}>
        {load.status === "error" && load.problem.code === "NOT_FOUND" ? (
          <Notice title="Nobody in the store has this address">
            <Text>Two records of one person may have been joined, or the person was deleted. The list has everybody who is there.</Text>
            <TextLink to={paths.people} label="See all people" />
          </Notice>
        ) : (
          <Loaded what="The person" load={load} onRetry={onRetry} rows={8}>
            {() => null}
          </Loaded>
        )}
      </Screen>
    );
  }
  const { person, cards, rulebooks, timeline, questions, around } = load.data;
  const names = new Map(around.nodes.map((node) => [node.id, node.label]));
  const company = others(id, around.edges, names);
  return (
    <Screen
      title={person.canonical_name}
      back={back}
      kicker={work(person)}
      lead={person.bio ?? undefined}
      aside={<TextLink to={paths.graph(`person:${id}`)} label="Show in the graph" />}
    >
      {questions.length > 0 ? <Questions id={id} questions={questions} /> : null}
      <Columns
        main={
          <>
            <CardsOf cards={cards} />
            <Accounts person={person} />
          </>
        }
        side={
          <>
            <Rules rulebooks={rulebooks} />
            <Company all={company} />
            {timeline.months.length > 0 ? (
              <Section title="Quotes by month">
                <MonthChart label="Quotes by month" points={timeline.months.map((month) => ({ month: month.month, for: month.for, against: month.against, label: monthName(month.month) }))} />
              </Section>
            ) : null}
            {person.settled.length > 0 ? <Settled settled={person.settled} /> : null}
            <Disclosure label="Delete this person for good">
              <Stack gap={2}>
                <Text variant="small">It deletes the person, the quotes and what follows from them. It cannot be undone, so it is not a button: only you can type it.</Text>
                <Command>{`fsh forget ${word(`person:${id}`)}`}</Command>
              </Stack>
            </Disclosure>
          </>
        }
      />
    </Screen>
  );
}

function Questions({ id, questions }: { id: string; questions: PersonData["questions"] }) {
  return (
    <Stack gap={3}>
      {questions.map((question) => {
        const candidate = question.candidates.find((one) => one.who === id);
        const { mention } = question;
        return (
          <Tint key={question.id} tone="mark">
            <Text weight="bold">{question.about === "link" ? "Is this page theirs?" : `Is “${mention.name ?? mention.handle ?? "this voice"}” the same person?`}</Text>
            <Text variant="small">{question.about === "link" ? (question.page ?? "A page without an address") : `${capital(mention.role ?? "voice")} in “${question.examples[0]?.title ?? "a text"}”`}</Text>
            {candidate && candidate.speaks_for.length > 0 ? <Text variant="small">{`For it: ${candidate.speaks_for.join(", ")}`}</Text> : null}
            {candidate && candidate.speaks_against.length > 0 ? <Text variant="small">{`Against it: ${candidate.speaks_against.join(", ")}`}</Text> : null}
            <TextLink to={paths.review("people", question.id)} label="Judge it with the proof beside it" weight="bold" />
          </Tint>
        );
      })}
    </Stack>
  );
}

function CardsOf({ cards }: { cards: PersonCards }) {
  const groups = Object.entries(cards.categories) as [string, PersonCard[]][];
  return (
    <Section title={some(cards.total, "card")} note="what this person has said, by topic; the scale is what everybody together says">
      {groups.length === 0 ? <Text tone="muted">No claim of this person is stored yet.</Text> : null}
      <Stack gap={2}>
        {groups
          .sort(([, a], [, b]) => b.length - a.length)
          .map(([category, rows], index) => (
            <Disclosure key={category} label={`${capital(plain(category))} (${rows.length})`} open={index === 0}>
              <List label={capital(plain(category))}>
                {rows.map((card) => (
                  <ListRow key={card.id} title={card.subject} to={paths.card(card.id)} trailing={<Balance value={card.support.value} />}>
                    <Text variant="small" tone="muted" lines={2}>
                      {card.claim}
                    </Text>
                    {card.stance === "disputes" ? (
                      <Stack direction="row">
                        <Badge label="speaks against it" tone="against" />
                      </Stack>
                    ) : null}
                  </ListRow>
                ))}
              </List>
            </Disclosure>
          ))}
      </Stack>
    </Section>
  );
}

function Accounts({ person }: { person: Person }) {
  return (
    <Section title="Accounts and pages" note="and why we think that they belong to this person">
      {person.links.length === 0 ? (
        <Text tone="muted">None is known.</Text>
      ) : (
        <Table
          label="Accounts and pages"
          columns={[{ label: "Account" }, { label: "Proof" }, { label: "State" }]}
          rows={person.links.map((link) => ({
            id: String(link.id),
            cells: [
              <TextLink key="link" source={link.url} label={`${link.platform}: ${link.handle ?? link.url}`} />,
              link.evidence ? capital(link.evidence) : "–",
              link.match_status === "confirmed" ? "Confirmed" : <Badge key="state" label="A guess" tone="outline" />,
            ],
          }))}
        />
      )}
    </Section>
  );
}

function Rules({ rulebooks }: { rulebooks: Rulebook[] }) {
  if (rulebooks.length === 0) {
    return null;
  }
  return (
    <Section title="Rulebook" note="their own rules, each with its cards">
      {rulebooks.map((book, index) => (
        <Disclosure key={`${book.category} ${index}`} label={book.title} open={index === 0}>
          <Stack gap={3}>
            {book.summary ? <Text tone="muted">{book.summary}</Text> : null}
            <List label={book.title} ordered>
              {book.rules.map((rule, at) => (
                <ListRow
                  key={at}
                  title={<Text>{rule.rule}</Text>}
                  trailing={rule.card_ids.map((id) => (
                    <TextLink key={id} to={paths.card(id)} label={`card ${id}`} />
                  ))}
                />
              ))}
            </List>
            <Text variant="small" tone="muted">{`Written on ${day(book.updated_at)}`}</Text>
          </Stack>
        </Disclosure>
      ))}
    </Section>
  );
}

function Company({ all }: { all: ReturnType<typeof others> }) {
  if (all.length === 0) {
    return null;
  }
  return (
    <Section title="Who says the same, and who the opposite">
      <List label="Who agrees and disagrees">
        {all.slice(0, 8).map((one) => (
          <ListRow
            key={one.id}
            title={one.name}
            to={paths.person(one.id)}
            trailing={
              <>
                {one.disagrees > 0 ? <Badge label={`opposite on ${some(one.disagrees, "card")}`} tone="against" /> : null}
                {one.agrees > 0 ? <Badge label={`same on ${some(one.agrees, "card")}`} tone="for" /> : null}
              </>
            }
          />
        ))}
      </List>
    </Section>
  );
}

/** Whom the owner has judged: `guest “A. Example”`. The text is one click away, in Review. */
const said = (mention: Mention) => `${mention.role ?? "voice"} “${mention.name ?? mention.handle ?? "without a name"}”`;

function Settled({ settled }: { settled: Person["settled"] }) {
  return (
    <Section title="What you have decided">
      <List label="What you have decided">
        {settled.map((one) => (
          <ListRow key={one.review_id} title={`${one.answer === "same" ? "The same person" : "Somebody else"}: ${said(one.mention)}`}>
            <Text variant="small" tone="muted">{`${day(one.at)}${one.proof.length > 0 ? `. Proof: ${one.proof.join(", ")}` : ""}`}</Text>
            <TextLink to={paths.settled} label="Take it back in Review" />
          </ListRow>
        ))}
      </List>
    </Section>
  );
}
