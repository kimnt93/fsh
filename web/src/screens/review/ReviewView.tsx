import type { Candidate, ContradictionDecision, Dropped, NextSample, PersonAnswer, PersonDecision, Proposal, ReviewType, Sample, SampleCause, SampleDecision } from "../../contract/fsh";
import {
  Badge,
  Balance,
  Button,
  Choice,
  Claim,
  Columns,
  Command,
  Facts,
  List,
  ListRow,
  Notice,
  Quote,
  Screen,
  Section,
  Stack,
  Text,
  TextArea,
  TextLink,
  Tint,
} from "../../primitives";
import { capital, claimLines, count, day, some } from "../format";
import type { Load } from "../load";
import { paths } from "../paths";
import { Loaded } from "../shared";
import { answersCommand, cardsCommand, contradictionCommand, MOST_ANSWERS, reopenCommand } from "./commands";
import {
  asked,
  explained,
  isFull,
  missing,
  openContradictions,
  ownAnswer,
  sawProposal,
  settledPersons,
  shownSample,
  tabCount,
  type PersonQuestion,
  type ReviewEvent,
  type ReviewState,
  type Tab,
} from "./state";

export interface ReviewProps {
  load: Load<ReviewState>;
  onRetry: () => void;
  dispatch: (event: ReviewEvent) => void;
  onTab: (tab: Tab) => void;
}

const LEAD = "Agents only propose. Nothing here holds until you have said so, and you can take every answer back.";

export function ReviewView({ load, onRetry, dispatch, onTab }: ReviewProps) {
  return (
    <Screen title="Review" lead={LEAD}>
      <Loaded what="The questions" load={load} onRetry={onRetry} rows={5}>
        {(state) => (
          <Stack gap={5}>
            <Choice
              label="What to judge"
              value={state.tab}
              onChange={onTab}
              options={[
                { value: "people", label: "People", count: tabCount(state.queue, "people"), waits: true },
                { value: "contradictions", label: "Contradictions", count: tabCount(state.queue, "contradictions"), waits: true },
                { value: "samples", label: "Cards to check", count: tabCount(state.queue, "samples"), waits: true },
                { value: "settled", label: "Settled" },
              ]}
            />
            <Waits state={state} dispatch={dispatch} />
            <DroppedLines state={state} dispatch={dispatch} />
            <Failed state={state} dispatch={dispatch} />
            <Body state={state} dispatch={dispatch} />
          </Stack>
        )}
      </Loaded>
    </Screen>
  );
}

const place = (total: number) => (total === 1 ? "the only one" : `the first of ${count(total)}`);

type Part = { state: ReviewState; dispatch: ReviewProps["dispatch"] };

function Body({ state, dispatch }: Part) {
  if (state.tab === "settled") {
    return <SettledList state={state} dispatch={dispatch} />;
  }
  if (isFull(state.queue, state.tab)) {
    return (
      <Notice title="Store these first">
        <Text>{`The list holds ${MOST_ANSWERS} answers, and ${state.tab === "contradictions" ? "that is enough for one time in the terminal" : "one command takes no more"}. The next ${state.tab === "samples" ? "card" : "question"} is here when they are stored.`}</Text>
      </Notice>
    );
  }
  const total = tabCount(state.queue, state.tab);
  if (state.tab === "people") {
    const question = asked(state);
    return question ? <PersonPart state={state} dispatch={dispatch} question={question} total={total} /> : <Done state={state} />;
  }
  if (state.tab === "contradictions") {
    return openContradictions(state).length > 0 ? <ContradictionPart state={state} dispatch={dispatch} total={total} /> : <Done state={state} />;
  }
  const sample = shownSample(state);
  return sample ? <SamplePart state={state} dispatch={dispatch} sample={sample} total={total} /> : <Done state={state} />;
}

function Done({ state }: { state: ReviewState }) {
  const { for_an_agent: agents, waiting, held, next_sample: next } = state.queue;
  const rest = waiting.person + waiting.contradiction + waiting.sample;
  const more = held.persons.length + held.contradictions.length + held.samples.length > 0;
  return (
    <Notice title={rest === 0 ? `Nothing ${more ? "else " : ""}waits for you` : "Nothing is left on this list"}>
      {state.tab === "samples" ? <Text>{nextText(next)}</Text> : null}
      {state.tab === "samples" && rest === 0 ? null : (
        <Text>{rest === 0 ? "A question comes here when an agent has a proposal that only you can settle." : `On the other lists: ${some(rest, "question")}.`}</Text>
      )}
      {agents > 0 ? (
        <Text variant="small">{`${some(agents, "question")} about people ${agents === 1 ? "waits" : "wait"} for an agent to look at first.`}</Text>
      ) : null}
    </Notice>
  );
}

/** When there is something to check again. */
function nextText(next: NextSample | null): string {
  if (next === null) {
    return "No cards are drawn while no version of the instructions for cards is in use.";
  }
  const { cards_missing: missing, day: until } = next;
  if (missing === 0) {
    return "The next cards are drawn at random when an agent works next.";
  }
  return `The next cards are drawn at random after ${some(missing, "more new card")}${until === null ? "" : `, or on ${day(until)}`}.`;
}

const nameOf = (question: PersonQuestion) => question.mention.name ?? question.mention.handle ?? question.page ?? "this voice";

/** An answer as a sentence, for the notice after it and for the two side by side. */
function answerText(as: PersonAnswer | undefined, who: string): string {
  switch (as) {
    case "same":
      return `It is ${who}`;
    case "not-same":
      return `It is not ${who}`;
    case "new":
      return "Somebody else, new to the store";
    case "no-person":
      return "Not a person, but a firm or a channel";
    case "owner":
      return "It could not decide";
    default:
      return "Open again";
  }
}

const known = (question: PersonQuestion | undefined, who: string | null) =>
  question?.candidates.find((one) => one.who === who)?.known.names[0] ?? who ?? "somebody";

/** “I. Verhoorn”: it is Ilse Verhoorn */
function heldText(question: PersonQuestion, { as, person }: PersonDecision): string {
  const said = answerText(as, known(question, person));
  return `“${nameOf(question)}”: ${said.charAt(0).toLowerCase()}${said.slice(1)}`;
}
const heldCards = ({ as }: ContradictionDecision) => (as === "explained" ? "both cards are right, each in its own case" : "the two cards do not contradict each other");

const CAUSES: readonly { value: SampleCause; label: string }[] = [
  { value: "quote", label: "The quote does not say it" },
  { value: "condition", label: "A condition is missing" },
  { value: "person", label: "It is another person" },
  { value: "worthless", label: "It says nothing of use" },
];

/** “Sell a third on day three”: wrong, a condition is missing */
function heldCard(sample: Sample, { as, cause }: SampleDecision): string {
  const why = CAUSES.find(({ value }) => value === cause)?.label ?? "";
  return `“${sample.card.subject}”: ${as === "right" ? "right" : as === "unclear" ? "cannot be told" : `wrong, ${why.charAt(0).toLowerCase()}${why.slice(1)}`}`;
}

/** The answers that the owner has given here and not yet confirmed. The page cannot store them: a terminal can. */
function Waits({ state, dispatch }: Part) {
  const { held, can_answer: ours } = state.queue;
  if (!ours) {
    return (
      <Notice title="Only you answer these questions">
        <Text>The page takes no answers while a program runs the dashboard. Start it yourself in a terminal of your own.</Text>
      </Notice>
    );
  }
  const back = (type: ReviewType, id: number) => () => dispatch({ type: "took_back", about: { type, id } });
  const [cards, samples] = [state.tab === "contradictions", state.tab === "samples"];
  const people = !cards && !samples;
  const elsewhere = (answers: number, about: string, list: string) =>
    answers > 0 ? <Text variant="small">{`${some(answers, "answer")} about ${about} ${answers === 1 ? "waits" : "wait"} for your terminal, too: see ${list}.`}</Text> : null;
  return (
    <>
      {people ? (
        <OneCommand
          rows={held.persons.map(({ decision, question }) => ({ id: decision.id, text: heldText(question, decision), back: back("person", decision.id) }))}
          command={answersCommand(held.persons.map(({ decision }) => decision))}
          word="people"
        />
      ) : null}
      {samples ? (
        <OneCommand
          rows={held.samples.map(({ decision, question }) => ({ id: decision.id, text: heldCard(question, decision), back: back("sample", decision.id) }))}
          command={cardsCommand(held.samples.map(({ decision }) => decision))}
          word="cards"
        />
      ) : null}
      {cards
        ? held.contradictions.map(({ decision, question }) => (
            <Notice key={decision.id} title={`Waits for your terminal: ${heldCards(decision)}`} action={{ label: "Take it back", onPress: back("contradiction", decision.id) }}>
              <Text variant="small">{`Card ${question.a.id} and card ${question.b.id}`}</Text>
              <Command>{contradictionCommand(decision)}</Command>
              <Text variant="small">{`Paste it in a terminal of your own, read what it says and type ${decision.id}.`}</Text>
            </Notice>
          ))
        : null}
      {cards ? null : elsewhere(held.contradictions.length, "two cards", "Contradictions")}
      {people ? null : elsewhere(held.persons.length, "people", "People")}
      {samples ? null : elsewhere(held.samples.length, "one card each", "Cards to check")}
    </>
  );
}

/** Answers that one command stores together, after the word that it asks for. */
function OneCommand({ rows, command, word }: { rows: { id: number; text: string; back: () => void }[]; command: string; word: string }) {
  const [first, ...more] = rows;
  return first ? (
    <Notice
      title={more.length === 0 ? `Waits for your terminal: ${first.text}` : `Waits for your terminal: ${some(rows.length, "answer")}`}
      action={more.length === 0 ? { label: "Take it back", onPress: first.back } : undefined}
    >
      {more.length > 0 ? (
        <List label="Answers for your terminal">
          {rows.map((row) => (
            <ListRow key={row.id} title={row.text} trailing={<Button label="Take it back" about={row.text} variant="secondary" onPress={row.back} />} />
          ))}
        </List>
      ) : null}
      <Command>{command}</Command>
      <Text variant="small">{`Paste it in a terminal of your own, read the list and type ${word}.`}</Text>
    </Notice>
  ) : null;
}

/** No answer leaves the list without a line that says why. */
function DroppedLines({ state, dispatch }: Part) {
  const { dropped, persons, contradictions, samples, can_answer: ours } = state.queue;
  return ours ? (
    <>
      {dropped.map(({ about, why }) => {
        const person = about?.type === "person" ? persons.find((row) => row.id === about.id) : undefined;
        const card = about?.type === "sample" ? samples.find((row) => row.id === about.id) : undefined;
        const what = person
          ? `“${nameOf(person)}”`
          : card
            ? `“${card.card.subject}”`
            : about?.type === "person"
              ? `question ${about.id}`
              : about?.type === "sample"
                ? `the card to check with number ${about.id}`
                : `contradiction ${about?.id ?? ""}`;
        const again = about?.type === "person" ? person?.status === "owner" : about?.type === "sample" ? card !== undefined : contradictions.some((row) => row.id === about?.id);
        return (
          <Notice key={about ? `${about.type}:${about.id}` : "all"} title={droppedTitle(why, what)} action={{ label: "All right", onPress: () => dispatch({ type: "took_back", about }) }}>
            <Text>{why === "unreadable" ? "Please answer again: what was on it is not stored." : again ? `Your answer was taken off the list, and the ${card ? "card" : "question"} is here again.` : "Your answer was taken off the list."}</Text>
          </Notice>
        );
      })}
    </>
  ) : null;
}

const droppedTitle = (why: Dropped["why"], what: string) =>
  why === "unreadable" ? "The list of your answers could not be read" : why === "changed" ? `${capital(what)} has changed since your answer` : `${capital(what)} does not wait for you any more`;

function Failed({ state, dispatch }: Part) {
  const { step } = state;
  if (step.name !== "failed") {
    return null;
  }
  const { problem } = step;
  return (
    <Notice
      tone="danger"
      title={"decide" in step.doing ? "Your answer was not saved" : "Your answer is still on the list"}
      action={problem.code === "CONFLICT" ? { label: "Go on", onPress: () => dispatch({ type: "closed" }) } : { label: "decide" in step.doing ? "Send it again" : "Try again", onPress: () => dispatch({ type: "again" }) }}
    >
      <Text>{`${capital(problem.message)}.`}</Text>
      {problem.hint ? <Text>{`What helps: ${problem.hint}.`}</Text> : null}
    </Notice>
  );
}

// --- who somebody is ----------------------------------------------------------------------------------------

function PersonPart({ state, dispatch, question, total }: Part & { question: PersonQuestion; total: number }) {
  const candidate = question.candidates[state.candidate];
  const { mention, examples, page } = question;
  const first = examples[0];
  const who = candidate?.known.names[0] ?? candidate?.who;
  const busy = state.step.name === "saving";
  return (
    <Section
      title={!who ? `Who is “${nameOf(question)}”?` : question.about === "link" ? `Is this the page of ${who}?` : `Is “${nameOf(question)}” the same person as ${who}?`}
      note={`${place(total)}; it decides ${some(question.cards, "card")}${question.about === "link" ? "" : ` in ${some(question.texts, "text")}`}`}
      focusOn={question.id}
    >
      <Columns
        share="even"
        main={
          <Tint>
            <Text weight="bold">{question.about === "link" ? "The page" : "In the text"}</Text>
            <Facts
              items={[
                ...(page === null ? [] : [{ label: "Page", value: <TextLink source={page} label={page} /> }]),
                ...(page === null || mention.name ? [{ label: "Name", value: mention.name ?? "–" }] : []),
                ...(mention.role ? [{ label: "As", value: mention.role }] : []),
                ...(mention.affiliation ? [{ label: "Firm", value: mention.affiliation }] : []),
                ...(mention.handle ? [{ label: "Account", value: `${mention.platform ?? ""}: ${mention.handle}` }] : []),
              ]}
            />
            {question.passage ? <Quote lines={10}>{question.passage}</Quote> : question.about === "link" ? null : <Text tone="muted">The text has no words around the name.</Text>}
            {question.why ? <Text variant="small" tone="muted">{`Why it is asked: ${question.why}.`}</Text> : null}
            {first ? (
              <Stack gap={1}>
                <TextLink source={first.url} label={first.title ?? "A text without a title"} />
                {first.text.others?.length ? <Text variant="small" tone="muted">{`Also in it: ${first.text.others.join(", ")}`}</Text> : null}
              </Stack>
            ) : null}
          </Tint>
        }
        side={
          <Tint>
            <Text weight="bold">In the store</Text>
            {question.candidates.length > 1 ? (
              <Choice
                label="People it could be"
                value={String(state.candidate)}
                onChange={(value) => dispatch({ type: "picked", candidate: Number(value) })}
                options={question.candidates.map((one, index) => ({ value: String(index), label: one.known.names[0] ?? one.who }))}
              />
            ) : null}
            {candidate ? <KnownPerson candidate={candidate} /> : <Text>Nobody in the store is close to this name.</Text>}
          </Tint>
        }
      />
      {!state.queue.can_answer ? null : state.step.name === "compare" ? (
        <Compare state={state} dispatch={dispatch} question={question} />
      ) : (
        <Stack gap={4}>
          <Stack direction="row" gap={3} wrap>
            {candidate ? <Button label="Yes, the same person" disabled={busy} onPress={() => dispatch({ type: "answered", as: "same" })} /> : null}
            <Button label="No, somebody new" variant="secondary" disabled={busy} onPress={() => dispatch({ type: "answered", as: "new" })} />
            {candidate ? <Button label="No, but I do not know who" variant="secondary" disabled={busy} onPress={() => dispatch({ type: "answered", as: "not-same" })} /> : null}
            <Button label="Not a person" variant="secondary" disabled={busy} onPress={() => dispatch({ type: "answered", as: "no-person" })} />
            <Button label="Later" variant="ghost" disabled={busy} onPress={() => dispatch({ type: "skipped" })} />
          </Stack>
          <ProposalPart state={state} dispatch={dispatch} question={question} />
        </Stack>
      )}
    </Section>
  );
}

function KnownPerson({ candidate }: { candidate: Candidate }) {
  const { known: facts, speaks_for: pro, speaks_against: contra } = candidate;
  return (
    <>
      <Facts
        items={[
          { label: "Name", value: <TextLink to={paths.person(candidate.who)} label={facts.names.join(", ")} /> },
          ...(facts.employer ? [{ label: "Firm", value: facts.employer }] : []),
          ...(facts.accounts?.length ? [{ label: "Accounts", value: facts.accounts.map((one) => `${one.platform}: ${one.handle ?? one.account_id ?? "?"}`).join(", ") }] : []),
          ...(facts.pages?.length ? [{ label: "Pages", value: facts.pages.map((one) => one.url).join(", ") }] : []),
        ]}
      />
      <Stack gap={2}>
        {pro.map((reason) => (
          <Stack key={reason} direction="row" gap={2} align="baseline">
            <Badge label="for" tone="for" />
            <Text>{capital(reason)}</Text>
          </Stack>
        ))}
        {contra.map((reason) => (
          <Stack key={reason} direction="row" gap={2} align="baseline">
            <Badge label="against" tone="against" />
            <Text>{capital(reason)}</Text>
          </Stack>
        ))}
      </Stack>
      {candidate.points === undefined ? null : <Text variant="small" tone="muted">{`${candidate.points} points. From 60 on, with a link or an id as proof, a text is linked without a question.`}</Text>}
    </>
  );
}

function ProposalText({ question, proposal }: { question: PersonQuestion; proposal: Proposal }) {
  return (
    <>
      <Text weight="bold">{`${answerText(proposal.answer, known(question, proposal.person_id))}.`}</Text>
      <Text>{proposal.reason}</Text>
      {proposal.quote ? <Quote>{proposal.quote}</Quote> : null}
    </>
  );
}

function ProposalPart({ state, dispatch, question }: Part & { question: PersonQuestion }) {
  const { proposal } = question;
  if (!proposal) {
    return null;
  }
  if (sawProposal(state, question)) {
    return (
      <Tint>
        <Text variant="small" tone="muted">
          The agent proposes
        </Text>
        <ProposalText question={question} proposal={proposal} />
      </Tint>
    );
  }
  return (
    <Stack direction="row" gap={3} align="center" wrap>
      <Text variant="small" tone="muted">
        An agent has a proposal. You see it when your answer is another one.
      </Text>
      <Button label="Show it now" variant="ghost" onPress={() => dispatch({ type: "asked_for_proposal" })} />
    </Stack>
  );
}

function Compare({ state, dispatch, question }: Part & { question: PersonQuestion }) {
  const { proposal } = question;
  if (state.step.name !== "compare" || !proposal) {
    return null;
  }
  const { mine } = state.step;
  return (
    <Section title="The agent sees it another way" note="nothing is saved yet" focusOn="compare" startFocused>
      <Columns
        share="even"
        main={
          <Tint>
            <Text variant="small" tone="muted">
              You
            </Text>
            <Text weight="bold">{`${answerText(mine.as, known(question, mine.person))}.`}</Text>
            <Stack direction="row">
              <Button label="Keep my answer" onPress={() => dispatch({ type: "kept" })} />
            </Stack>
          </Tint>
        }
        side={
          <Tint>
            <Text variant="small" tone="muted">
              The agent
            </Text>
            <ProposalText question={question} proposal={proposal} />
            <Stack direction="row">
              <Button label="Take the agent’s answer" variant="secondary" onPress={() => dispatch({ type: "took_proposal" })} />
            </Stack>
          </Tint>
        }
      />
    </Section>
  );
}

function SettledList({ state, dispatch }: Part) {
  const rows = settledPersons(state);
  if (rows.length === 0) {
    return (
      <Notice title="You have settled nothing yet">
        <Text>Your answers about people stand here, so that you can take one back.</Text>
      </Notice>
    );
  }
  const { reopening, queue } = state;
  return (
    <Section title="Your answers about people" note="taking one back opens the question again">
      <List label="Your answers">
        {rows.map((row) => {
          const made = ownAnswer(row);
          const candidate = row.candidates.find((one) => one.who === made?.person_id);
          const proof = candidate?.speaks_for ?? [];
          return (
            <ListRow
              key={row.id}
              title={`“${nameOf(row)}”: ${answerText(made?.answer, known(row, made?.person_id ?? null))}`}
              trailing={queue.can_answer ? <Button label="Take it back" about={`“${nameOf(row)}”`} variant="secondary" onPress={() => dispatch({ type: "reopening", id: row.id })} /> : null}
            >
              <Text variant="small" tone="muted">
                {[row.examples[0]?.title, made ? day(made.created_at) : null, proof.length > 0 ? `proof: ${proof.join(", ")}` : null].filter(Boolean).join(" · ")}
              </Text>
              {reopening === row.id ? (
                <Command note={`Paste it in a terminal of your own and type ${row.id}. The question is open again then, and comes back to you when an agent has looked at it.`}>{reopenCommand(row.id)}</Command>
              ) : null}
            </ListRow>
          );
        })}
      </List>
      {reopening === null ? (
        <>
          <Text variant="small" tone="muted">
            The same in a terminal:
          </Text>
          <Command>{`fsh review decide ${rows[0]?.id ?? 1} --as reopen --reason "why"`}</Command>
        </>
      ) : null}
    </Section>
  );
}

// --- two cards that say the opposite --------------------------------------------------------------------------

function ContradictionPart({ state, dispatch, total }: Part & { total: number }) {
  const one = openContradictions(state)[0];
  if (!one) {
    return null;
  }
  const { draft } = state;
  const lacks = missing(draft);
  const busy = state.step.name === "saving";
  const send = () => dispatch({ type: "sent", decision: explained(one, draft) });
  const ours = state.queue.can_answer;
  const side = (card: typeof one.a, label: string, value: string, onChange: (text: string) => void) => (
    <Tint>
      <Stack direction="row" gap={2} justify="between" align="center" wrap>
        <TextLink to={paths.card(card.id)} label={`Card ${card.id}`} weight="bold" />
        <Balance value={card.support.value} />
      </Stack>
      <Claim lines={claimLines(card.claim)} />
      {card.conditions.length > 0 ? <Text variant="small" tone="muted">{`Holds when: ${card.conditions.join("; ")}`}</Text> : null}
      {ours && draft.verdict === "explained" ? <TextArea label={label} value={value} onChange={onChange} /> : null}
    </Tint>
  );
  return (
    <Section
      title="Two cards say the opposite"
      note={`${place(total)}; open for ${some(one.days, "day")}. While it is open, the people of each card count against the other one`}
      focusOn={one.id}
    >
      <Text>{`Why an agent sees it so: ${one.reason}`}</Text>
      {ours ? (
        <Choice
          label="Your answer"
          value={draft.verdict}
          onChange={(verdict) => dispatch({ type: "drafted", draft: { verdict } })}
          options={[
            { value: "explained", label: "Both are right, each in its own case" },
            { value: "withdrawn", label: "They do not contradict" },
          ]}
        />
      ) : null}
      <Columns
        share="even"
        main={side(one.a, "This one is right when", draft.whenA, (whenA) => dispatch({ type: "drafted", draft: { whenA } }))}
        side={side(one.b, "This one is right when", draft.whenB, (whenB) => dispatch({ type: "drafted", draft: { whenB } }))}
      />
      {ours ? (
        <>
          <TextArea label="Your reason" hint="It is stored with your answer." value={draft.reason} onChange={(reason) => dispatch({ type: "drafted", draft: { reason } })} />
          <Stack direction="row" gap={3} align="center" wrap>
            <Button label="Save the answer" disabled={busy || lacks.length > 0} onPress={send} />
            <Button label="Later" variant="ghost" disabled={busy} onPress={() => dispatch({ type: "skipped" })} />
            {lacks.length > 0 ? <Text variant="small" tone="muted">{`Still missing: ${lacks.join(", ")}.`}</Text> : null}
          </Stack>
        </>
      ) : null}
    </Section>
  );
}

// --- a card drawn at random -----------------------------------------------------------------------------------

function SamplePart({ state, dispatch, sample, total }: Part & { sample: Sample; total: number }) {
  const busy = state.step.name === "saving";
  // How long it took, the page adds.
  const send = (as: SampleDecision["as"], cause: SampleCause | null = null) => dispatch({ type: "sent", decision: { type: "sample", id: sample.id, mark: sample.mark, as, cause, seconds: null } });
  const { conditions = [], numbers = {}, invalidation } = sample.card;
  const listed = Object.entries(numbers).map(([name, value]) => `${name} ${value}`);
  return (
    <Section title="Does the card say what the quote says?" note={`${place(total)}, drawn at random`} focusOn={sample.id}>
      <Columns
        share="even"
        main={
          <Tint>
            <Text variant="small" tone="muted">
              The text
            </Text>
            <Quote>{sample.quote}</Quote>
            <Stack direction="row" gap={2} align="baseline" wrap>
              <Text weight="bold">{sample.person ?? "Unknown voice"}</Text>
              <TextLink source={sample.link} label={sample.title ?? "A text without a title"} />
              <Text variant="small">{day(sample.day_said)}</Text>
            </Stack>
          </Tint>
        }
        side={
          <Tint>
            <Text variant="small" tone="muted">
              The card
            </Text>
            <TextLink to={paths.card(sample.card.id)} label={sample.card.subject} weight="bold" />
            <Claim lines={claimLines(sample.card.claim)} />
            {conditions.length > 0 ? <Text variant="small" tone="muted">{`Holds when: ${conditions.join("; ")}`}</Text> : null}
            {listed.length > 0 ? <Text variant="small" tone="muted">{`Its numbers: ${listed.join("; ")}`}</Text> : null}
            {invalidation ? <Text variant="small" tone="muted">{`No longer holds when: ${invalidation}`}</Text> : null}
          </Tint>
        }
      />
      {!state.queue.can_answer ? null : state.draft.cause === "asked" ? (
        <Stack gap={3}>
          <Text weight="bold">What is wrong with it?</Text>
          <Stack direction="row" gap={3} wrap>
            {CAUSES.map((cause) => (
              <Button key={cause.value} label={cause.label} variant="secondary" disabled={busy} onPress={() => send("wrong", cause.value)} />
            ))}
            <Button label="Back" variant="ghost" onPress={() => dispatch({ type: "drafted", draft: { cause: "" } })} />
          </Stack>
        </Stack>
      ) : (
        <Stack direction="row" gap={3} wrap>
          <Button label="Right" disabled={busy} onPress={() => send("right")} />
          <Button label="Wrong" variant="secondary" disabled={busy} onPress={() => dispatch({ type: "drafted", draft: { cause: "asked" } })} />
          <Button label="Cannot be told" variant="secondary" disabled={busy} onPress={() => send("unclear")} />
          <Button label="Later" variant="ghost" disabled={busy} onPress={() => dispatch({ type: "skipped" })} />
        </Stack>
      )}
    </Section>
  );
}
