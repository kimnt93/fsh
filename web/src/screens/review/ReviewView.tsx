import type { Candidate, Decision, PersonAnswer, ReviewDecision, Sample } from "../../contract/fsh";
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
import {
  missing,
  openContradictions,
  openPersons,
  openSamples,
  proposalOf,
  settledPersons,
  tabCount,
  undo,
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
            <Saved state={state} dispatch={dispatch} />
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
  const total = tabCount(state.queue, state.tab);
  if (state.tab === "people") {
    const question = openPersons(state)[0];
    return question ? <PersonPart state={state} dispatch={dispatch} question={question} total={total} /> : <Done state={state} />;
  }
  if (state.tab === "contradictions") {
    return openContradictions(state).length > 0 ? <ContradictionPart state={state} dispatch={dispatch} total={total} /> : <Done state={state} />;
  }
  const sample = openSamples(state)[0];
  return sample ? <SamplePart state={state} dispatch={dispatch} sample={sample} total={total} /> : <Done state={state} />;
}

function Done({ state }: { state: ReviewState }) {
  const { for_an_agent: agents, waiting } = state.queue;
  const rest = waiting.person + waiting.contradiction + waiting.sample;
  return (
    <Notice title={rest === 0 ? "Nothing waits for you" : "Nothing is left on this list"}>
      <Text>{rest === 0 ? "A question comes here when an agent has a proposal that only you can settle." : `On the other lists: ${some(rest, "question")}.`}</Text>
      {agents > 0 ? (
        <Text variant="small">{`${some(agents, "question")} about people ${agents === 1 ? "waits" : "wait"} for an agent to look at first.`}</Text>
      ) : null}
    </Notice>
  );
}

const nameOf = (question: PersonQuestion) => question.mention.name ?? question.mention.handle ?? "this voice";

/** An answer as a sentence, for the notice after it and for the two side by side. */
function answerText(as: PersonAnswer | "reopen" | undefined, who: string): string {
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

function savedText(state: ReviewState, decision: Decision): string {
  if (decision.type === "person") {
    const question = state.queue.persons.find((row) => row.id === decision.id);
    return `“${question ? nameOf(question) : decision.id}”: ${answerText(decision.as, known(question, decision.person)).toLowerCase().replace((known(question, decision.person)).toLowerCase(), known(question, decision.person))}`;
  }
  if (decision.type === "contradiction") {
    return decision.as === "explained" ? "both cards are right, each in its own case" : "the two cards do not contradict each other";
  }
  return `the card is ${decision.as}`;
}

function Saved({ state, dispatch }: Part) {
  if (!state.saved) {
    return null;
  }
  const { decision } = state.saved;
  return (
    <Notice title={`Saved: ${savedText(state, decision)}`} action={{ label: "Take it back", onPress: () => dispatch({ type: "sent", decision: undo(decision) }) }}>
      <Text variant="small">The numbers of the cards behind it have changed with it.</Text>
    </Notice>
  );
}

function Failed({ state, dispatch }: Part) {
  const { step } = state;
  if (step.name !== "failed") {
    return null;
  }
  const { problem } = step;
  return (
    <Notice
      tone="danger"
      title="Your answer was not saved"
      action={problem.code === "CONFLICT" ? { label: "Go on", onPress: () => dispatch({ type: "closed" }) } : { label: "Send it again", onPress: () => dispatch({ type: "again" }) }}
    >
      <Text>{`${capital(problem.message)}.`}</Text>
      {problem.hint ? <Text>{`What helps: ${problem.hint}.`}</Text> : null}
    </Notice>
  );
}

// --- who somebody is ----------------------------------------------------------------------------------------

function PersonPart({ state, dispatch, question, total }: Part & { question: PersonQuestion; total: number }) {
  const candidate = question.candidates[state.candidate];
  const { mention, examples } = question;
  const first = examples[0];
  const busy = state.step.name === "saving";
  return (
    <Section
      title={candidate ? `Is “${nameOf(question)}” the same person as ${candidate.known.names[0] ?? candidate.who}?` : `Who is “${nameOf(question)}”?`}
      note={`${place(total)}; it decides ${some(question.cards, "card")} in ${some(question.texts, "text")}`}
      focusOn={question.id}
    >
      <Columns
        share="even"
        main={
          <Tint>
            <Text weight="bold">In the text</Text>
            <Facts
              items={[
                { label: "Name", value: mention.name ?? "–" },
                ...(mention.role ? [{ label: "As", value: mention.role }] : []),
                ...(mention.affiliation ? [{ label: "Firm", value: mention.affiliation }] : []),
                ...(mention.handle ? [{ label: "Account", value: `${mention.platform ?? ""}: ${mention.handle}` }] : []),
              ]}
            />
            {question.passage ? <Quote lines={10}>{question.passage}</Quote> : <Text tone="muted">The text has no words around the name.</Text>}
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
      {state.step.name === "compare" ? (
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
          <Proposal state={state} dispatch={dispatch} question={question} />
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
      <Text variant="small" tone="muted">{`${candidate.points} points. From 60 on, with a link or an id as proof, a text is linked without a question.`}</Text>
    </>
  );
}

function ProposalText({ question, proposal }: { question: PersonQuestion; proposal: ReviewDecision }) {
  return (
    <>
      <Text weight="bold">{`${answerText(proposal.proposed, known(question, proposal.person_id))}.`}</Text>
      <Text>{proposal.reason}</Text>
      {proposal.quote ? <Quote>{proposal.quote}</Quote> : null}
    </>
  );
}

function Proposal({ state, dispatch, question }: Part & { question: PersonQuestion }) {
  const proposal = proposalOf(question);
  if (!proposal) {
    return null;
  }
  if (state.sawProposal) {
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
  const proposal = proposalOf(question);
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
  const busy = state.step.name === "saving";
  return (
    <Section title="Your answers about people" note="taking one back opens the question again">
      <List label="Your answers">
        {rows.map((row) => {
          const made = row.decisions.findLast((decision) => decision.by === "owner");
          const candidate = row.candidates.find((one) => one.who === made?.person_id);
          return (
            <ListRow
              key={row.id}
              title={`“${nameOf(row)}”: ${answerText(made?.answer, known(row, made?.person_id ?? null))}`}
              trailing={
                <Button
                  label="Take it back"
                  variant="secondary"
                  disabled={busy}
                  onPress={() => dispatch({ type: "sent", decision: { type: "person", id: row.id, as: "reopen", person: made?.person_id ?? null, saw_proposal: false } })}
                />
              }
            >
              <Text variant="small" tone="muted">
                {[row.examples[0]?.title, made?.created_at ? day(made.created_at) : "just now", candidate ? `proof: ${candidate.speaks_for.join(", ")}` : null].filter(Boolean).join(" · ")}
              </Text>
            </ListRow>
          );
        })}
      </List>
      <Text variant="small" tone="muted">
        The same in a terminal:
      </Text>
      <Command>{`fsh review decide ${rows[0]?.id ?? 1} --as reopen --reason "why"`}</Command>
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
  const send = () =>
    dispatch({
      type: "sent",
      decision: {
        type: "contradiction",
        id: one.id,
        as: draft.verdict,
        reason: draft.reason.trim(),
        ...(draft.verdict === "explained" ? { when_a: draft.whenA.trim(), when_b: draft.whenB.trim() } : {}),
      },
    });
  const side = (card: typeof one.a, label: string, value: string, onChange: (text: string) => void) => (
    <Tint>
      <Stack direction="row" gap={2} justify="between" align="center" wrap>
        <TextLink to={paths.card(card.id)} label={`Card ${card.id}`} weight="bold" />
        <Balance value={card.support.value} />
      </Stack>
      <Claim lines={claimLines(card.claim)} />
      {card.conditions.length > 0 ? <Text variant="small" tone="muted">{`Holds when: ${card.conditions.join("; ")}`}</Text> : null}
      {draft.verdict === "explained" ? <TextArea label={label} value={value} onChange={onChange} /> : null}
    </Tint>
  );
  return (
    <Section
      title="Two cards say the opposite"
      note={`${place(total)}; open for ${some(one.days, "day")}. While it is open, the people of each card count against the other one`}
      focusOn={one.id}
    >
      <Text>{`Why an agent sees it so: ${one.reason}`}</Text>
      <Choice
        label="Your answer"
        value={draft.verdict}
        onChange={(verdict) => dispatch({ type: "drafted", draft: { verdict } })}
        options={[
          { value: "explained", label: "Both are right, each in its own case" },
          { value: "withdrawn", label: "They do not contradict" },
        ]}
      />
      <Columns
        share="even"
        main={side(one.a, "This one is right when", draft.whenA, (whenA) => dispatch({ type: "drafted", draft: { whenA } }))}
        side={side(one.b, "This one is right when", draft.whenB, (whenB) => dispatch({ type: "drafted", draft: { whenB } }))}
      />
      <TextArea label="Your reason" hint="It is stored with your answer." value={draft.reason} onChange={(reason) => dispatch({ type: "drafted", draft: { reason } })} />
      <Stack direction="row" gap={3} align="center" wrap>
        <Button label="Save the answer" disabled={busy || lacks.length > 0} onPress={send} />
        <Button label="Later" variant="ghost" disabled={busy} onPress={() => dispatch({ type: "skipped" })} />
        {lacks.length > 0 ? <Text variant="small" tone="muted">{`Still missing: ${lacks.join(", ")}.`}</Text> : null}
      </Stack>
    </Section>
  );
}

// --- a card drawn at random -----------------------------------------------------------------------------------

const CAUSES = [
  { value: "quote", label: "The quote does not say it" },
  { value: "condition", label: "A condition is missing" },
  { value: "person", label: "It is another person" },
  { value: "worthless", label: "It says nothing of use" },
] as const;

function SamplePart({ state, dispatch, sample, total }: Part & { sample: Sample; total: number }) {
  const busy = state.step.name === "saving";
  const send = (as: "right" | "wrong" | "unclear", cause: string | null = null) => dispatch({ type: "sent", decision: { type: "sample", id: sample.id, as, cause } });
  return (
    <Section title="Does the card say what the quote says?" note={`${place(total)}, drawn at random on ${day(sample.drawn_at)}`} focusOn={sample.id}>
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
              <TextLink source={sample.link} label={sample.title} />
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
          </Tint>
        }
      />
      {state.draft.cause === "asked" ? (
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
