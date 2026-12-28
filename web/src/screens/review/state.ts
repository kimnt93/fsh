import type { Decision, PersonAnswer, PersonReview, PersonReviewGap, ReviewDecision, ReviewQueue, ReviewType } from "../../contract/fsh";
import type { Problem } from "../load";
import type { ReviewTab } from "../paths";

// Judging, one question at a time. The owner answers before the agent's proposal is on the screen;
// if the two differ, both stand side by side and the owner keeps the answer or takes the other one.

export type Tab = ReviewTab | "settled";
export type PersonQuestion = PersonReview & PersonReviewGap;
export type Answer = Extract<Decision, { type: "person" }>;

export type Step =
  | { name: "ask" }
  /** The agent has proposed something else. */
  | { name: "compare"; mine: Answer }
  | { name: "saving"; decision: Decision }
  | { name: "failed"; decision: Decision; problem: Problem };

export interface Draft {
  /** Contradictions: what the two cards are to each other. */
  verdict: "explained" | "withdrawn";
  whenA: string;
  whenB: string;
  reason: string;
  /** Samples: why a card is wrong. */
  cause: string;
}

export interface ReviewState {
  queue: ReviewQueue;
  tab: Tab;
  /** The question that the address asks for; after an answer the next one. */
  id: number | null;
  skipped: number[];
  /** Which of the known people is beside the text. */
  candidate: number;
  sawProposal: boolean;
  draft: Draft;
  step: Step;
  /** The last answer, to take it back; with the queue as it was before it. */
  saved: { decision: Decision; before: ReviewQueue } | null;
}

export type ReviewEvent =
  | { type: "picked"; candidate: number }
  | { type: "asked_for_proposal" }
  | { type: "answered"; as: PersonAnswer }
  | { type: "kept" }
  | { type: "took_proposal" }
  | { type: "drafted"; draft: Partial<Draft> }
  | { type: "sent"; decision: Decision }
  | { type: "skipped" }
  | { type: "saved" }
  | { type: "failed"; problem: Problem }
  | { type: "again" }
  | { type: "closed" };

const noDraft: Draft = { verdict: "explained", whenA: "", whenB: "", reason: "", cause: "" };

export const startReview = (queue: ReviewQueue, tab: Tab, id: number | null = null): ReviewState => ({
  queue,
  tab,
  id,
  skipped: [],
  candidate: 0,
  sawProposal: false,
  draft: noDraft,
  step: { name: "ask" },
  saved: null,
});

const fresh = { id: null, candidate: 0, sawProposal: false, draft: noDraft, step: { name: "ask" } } as const;

/** The rows of a tab that wait, the skipped ones last. */
function waiting<T extends { id: number }>(rows: readonly T[], { id, skipped }: ReviewState): T[] {
  const rank = (row: T) => (row.id === id ? -1 : skipped.indexOf(row.id) + 1);
  return [...rows].sort((a, b) => rank(a) - rank(b));
}

export const openPersons = (state: ReviewState) => waiting(state.queue.persons.filter((row) => row.status === "owner"), state);
export const openContradictions = (state: ReviewState) => waiting(state.queue.contradictions, state);
export const openSamples = (state: ReviewState) => waiting(state.queue.samples, state);
export const settledPersons = (state: ReviewState) => state.queue.persons.filter((row) => row.status === "settled");

/** What the agent has proposed for a question, if it has looked at it. */
export const proposalOf = (question: PersonReview): ReviewDecision | undefined =>
  question.decisions.findLast((decision) => decision.by === "agent" && decision.proposed !== undefined);

/** Whom an answer names: `same` and `not-same` are about the person beside the text. */
const named = (as: PersonAnswer) => as === "same" || as === "not-same";

export const agrees = (mine: Answer, proposal: ReviewDecision) =>
  mine.as === proposal.proposed && (!named(mine.as as PersonAnswer) || mine.person === proposal.person_id);

const typeOf: Record<ReviewTab, ReviewType> = { people: "person", contradictions: "contradiction", samples: "sample" };
export const tabCount = (queue: ReviewQueue, tab: ReviewTab) => queue.waiting[typeOf[tab]];

/** The queue after an answer: the question no longer waits. */
function settle(queue: ReviewQueue, decision: Decision): ReviewQueue {
  const left = { ...queue.waiting, [decision.type]: queue.waiting[decision.type] - 1 };
  if (decision.type === "contradiction") {
    return { ...queue, waiting: left, contradictions: queue.contradictions.filter((row) => row.id !== decision.id) };
  }
  if (decision.type === "sample") {
    return { ...queue, waiting: left, samples: queue.samples.filter((row) => row.id !== decision.id) };
  }
  if (decision.as === "reopen") {
    return {
      ...queue,
      waiting: { ...queue.waiting, person: queue.waiting.person + 1 },
      persons: queue.persons.map((row) =>
        row.id === decision.id ? { ...row, status: "owner", decisions: row.decisions.filter((made) => made.by === "agent") } : row,
      ),
    };
  }
  const made: ReviewDecision = { answer: decision.as, person_id: decision.person, reason: "", quote: null, by: "owner", created_at: "" };
  return {
    ...queue,
    waiting: left,
    persons: queue.persons.map((row) => (row.id === decision.id ? { ...row, status: "settled", decisions: [...row.decisions, made] } : row)),
  };
}

export function reviewReducer(state: ReviewState, event: ReviewEvent): ReviewState {
  const { step } = state;
  switch (event.type) {
    case "picked":
      return { ...state, candidate: event.candidate };
    case "asked_for_proposal":
      return { ...state, sawProposal: true };
    case "answered": {
      const question = openPersons(state)[0];
      if (!question || step.name === "saving") {
        return state;
      }
      const person = named(event.as) ? (question.candidates[state.candidate]?.who ?? null) : null;
      const mine: Answer = { type: "person", id: question.id, as: event.as, person, saw_proposal: state.sawProposal };
      const proposal = proposalOf(question);
      // Whoever has read the proposal already knows that it differs.
      const differs = proposal !== undefined && !state.sawProposal && !agrees(mine, proposal);
      return { ...state, saved: null, step: differs ? { name: "compare", mine } : { name: "saving", decision: mine } };
    }
    case "kept":
      return step.name === "compare" ? { ...state, step: { name: "saving", decision: step.mine } } : state;
    case "took_proposal": {
      const question = openPersons(state)[0];
      const proposal = question && proposalOf(question);
      if (step.name !== "compare" || proposal?.proposed === undefined) {
        return state;
      }
      return { ...state, step: { name: "saving", decision: { ...step.mine, as: proposal.proposed, person: proposal.person_id, saw_proposal: true } } };
    }
    case "drafted":
      return { ...state, draft: { ...state.draft, ...event.draft } };
    case "sent":
      return step.name === "saving" ? state : { ...state, saved: null, step: { name: "saving", decision: event.decision } };
    case "skipped": {
      const rows = state.tab === "people" ? openPersons(state) : state.tab === "contradictions" ? openContradictions(state) : openSamples(state);
      const first = rows[0];
      return first ? { ...state, ...fresh, saved: null, skipped: [...state.skipped.filter((id) => id !== first.id), first.id] } : state;
    }
    case "saved": {
      if (step.name !== "saving") {
        return state;
      }
      const { decision } = step;
      if (decision.as === "reopen" || (decision.type === "contradiction" && decision.as === "open")) {
        // Taken back: the question is there again, first in line, as it was before the answer.
        const undone = state.saved?.decision.id === decision.id && state.saved.decision.type === decision.type ? state.saved.before : settle(state.queue, decision);
        return { ...state, ...fresh, queue: undone, id: decision.id, saved: null };
      }
      return { ...state, ...fresh, queue: settle(state.queue, decision), saved: { decision, before: state.queue } };
    }
    case "failed":
      return step.name === "saving" ? { ...state, step: { name: "failed", decision: step.decision, problem: event.problem } } : state;
    case "again":
      return step.name === "failed" ? { ...state, step: { name: "saving", decision: step.decision } } : state;
    case "closed":
      return { ...state, step: { name: "ask" } };
  }
}

/** The decision that takes another one back. */
export function undo(decision: Decision): Decision {
  switch (decision.type) {
    case "person":
      return { ...decision, as: "reopen" };
    case "sample":
      return { ...decision, as: "reopen", cause: null };
    case "contradiction":
      return { type: "contradiction", id: decision.id, as: "open", reason: "taken back" };
  }
}

/** What is still missing before a contradiction can be settled; empty when nothing is. */
export function missing({ verdict, whenA, whenB, reason }: Draft): string[] {
  return [
    verdict === "explained" && whenA.trim() === "" ? "when the first one is right" : "",
    verdict === "explained" && whenB.trim() === "" ? "when the second one is right" : "",
    reason.trim() === "" ? "your reason" : "",
  ].filter(Boolean);
}
