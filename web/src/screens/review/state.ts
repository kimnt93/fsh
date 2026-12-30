import type { ContradictionDecision, Decision, Dropped, PersonAnswer, PersonDecision, PersonReview, Proposal, ReviewDecision, ReviewQueue, ReviewType, Sample } from "../../contract/fsh";
import { flat } from "../format";
import type { Problem } from "../load";
import type { ReviewTab } from "../paths";
import { MOST_ANSWERS } from "./commands";

// Judging, one question at a time. The owner answers before the agent's proposal is on the screen;
// if the two differ, both stand side by side and the owner keeps the answer or takes the other one.
// An answer waits on a list in this browser until its command was typed in a terminal.

export type Tab = ReviewTab | "settled";
export type PersonQuestion = PersonReview;
export type Answer = PersonDecision;

/** What the page does with its list. */
export type Doing = { decide: Decision } | { takeBack: Dropped["about"] };

export type Step =
  | { name: "ask" }
  /** The agent has proposed something else. */
  | { name: "compare"; mine: Answer }
  | { name: "saving"; doing: Doing }
  | { name: "failed"; doing: Doing; problem: Problem };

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
  /** The questions whose proposal the owner knows. */
  saw: number[];
  draft: Draft;
  step: Step;
  /** The settled question whose way back is on the screen. */
  reopening: number | null;
}

export type ReviewEvent =
  | { type: "picked"; candidate: number }
  | { type: "asked_for_proposal" }
  | { type: "answered"; as: Answer["as"]; seconds?: number | null }
  | { type: "kept" }
  | { type: "took_proposal" }
  | { type: "drafted"; draft: Partial<Draft> }
  | { type: "sent"; decision: Decision }
  | { type: "took_back"; about: Dropped["about"] }
  | { type: "reopening"; id: number }
  | { type: "skipped" }
  | { type: "saved" }
  | { type: "failed"; problem: Problem }
  | { type: "again" }
  | { type: "closed" }
  /** The questions were asked again, or another window has changed the list. */
  | { type: "read"; queue: ReviewQueue; saw: number[] };

const noDraft: Draft = { verdict: "explained", whenA: "", whenB: "", reason: "", cause: "" };
const ask: Step = { name: "ask" };

export const startReview = (queue: ReviewQueue, tab: Tab, id: number | null = null, saw: number[] = []): ReviewState => ({
  queue,
  tab,
  id,
  skipped: [],
  candidate: 0,
  saw,
  draft: noDraft,
  step: ask,
  reopening: null,
});

const fresh = { id: null, candidate: 0, draft: noDraft, step: ask } as const;

/** The rows of a tab that wait, the skipped ones last. */
function waiting<T extends { id: number }>(rows: readonly T[], { id, skipped }: ReviewState): T[] {
  const rank = (row: T) => (row.id === id ? -1 : skipped.indexOf(row.id) + 1);
  return [...rows].sort((a, b) => rank(a) - rank(b));
}

export const openPersons = (state: ReviewState) => waiting(state.queue.persons.filter((row) => row.status === "owner"), state);
export const openContradictions = (state: ReviewState) => waiting(state.queue.contradictions, state);
export const openSamples = (state: ReviewState) => waiting(state.queue.samples, state);
export const settledPersons = (state: ReviewState) => state.queue.persons.filter((row) => row.status === "settled");

/** The person question on the screen: none while the list is full. */
export const asked = (state: ReviewState): PersonReview | undefined => (state.tab === "people" && !isFull(state.queue, "people") ? openPersons(state)[0] : undefined);

/** The card to judge on the screen: none while the list is full. */
export const shownSample = (state: ReviewState): Sample | undefined => (state.tab === "samples" && !isFull(state.queue, "samples") ? openSamples(state)[0] : undefined);

/** One command takes no more; what waits comes first then. */
export const isFull = ({ held }: ReviewQueue, tab: Tab) => (tab === "people" ? held.persons : tab === "contradictions" ? held.contradictions : tab === "samples" ? held.samples : []).length >= MOST_ANSWERS;

export const sawProposal = (state: ReviewState, question: PersonReview) => state.saw.includes(question.id);

/** Whom an answer names: `same` and `not-same` are about the person beside the text. */
const named = (as: PersonAnswer) => as === "same" || as === "not-same";

export const agrees = (mine: Answer, proposal: Proposal) => mine.as === proposal.answer && (!named(mine.as) || mine.person === proposal.person_id);

const typeOf: Record<ReviewTab, ReviewType> = { people: "person", contradictions: "contradiction", samples: "sample" };
export const tabCount = (queue: ReviewQueue, tab: ReviewTab) => queue.waiting[typeOf[tab]];

const add = (queue: ReviewQueue, type: ReviewType, by: 1 | -1) => ({ ...queue.waiting, [type]: queue.waiting[type] + by });
const without = <T extends { id: number }>(rows: T[], id: number) => rows.filter((row) => row.id !== id);
const isAbout = (dropped: Dropped, type: ReviewType, id: number) => dropped.about?.type === type && dropped.about.id === id;

/** The queue with an answer on the list: its question no longer waits. */
export function hold(queue: ReviewQueue, decision: Decision): ReviewQueue {
  const { type, id } = decision;
  const left = { ...queue, waiting: add(queue, type, -1), dropped: queue.dropped.filter((one) => !isAbout(one, type, id)) };
  if (type === "sample") {
    const question = queue.samples.find((row) => row.id === id);
    return question ? { ...left, samples: without(queue.samples, id), held: { ...queue.held, samples: [...queue.held.samples, { decision, question }] } } : queue;
  }
  if (type === "contradiction") {
    const question = queue.contradictions.find((row) => row.id === id);
    return question ? { ...left, contradictions: without(queue.contradictions, id), held: { ...queue.held, contradictions: [...queue.held.contradictions, { decision, question }] } } : queue;
  }
  const question = queue.persons.find((row) => row.id === id && row.status === "owner");
  return question ? { ...left, persons: without(queue.persons, id), held: { ...queue.held, persons: [...queue.held.persons, { decision, question }] } } : queue;
}

/** The queue with an answer, or a line about one, taken from the list. */
export function release(queue: ReviewQueue, about: Dropped["about"]): ReviewQueue {
  if (about === null) {
    return { ...queue, dropped: queue.dropped.filter((one) => one.about !== null) };
  }
  const { type, id } = about;
  const left = { ...queue, dropped: queue.dropped.filter((one) => !isAbout(one, type, id)) };
  if (type === "person") {
    const mine = queue.held.persons.find(({ decision }) => decision.id === id);
    return mine ? { ...left, waiting: add(queue, type, 1), persons: [mine.question, ...queue.persons], held: { ...queue.held, persons: queue.held.persons.filter((one) => one !== mine) } } : left;
  }
  if (type === "sample") {
    const mine = queue.held.samples.find(({ decision }) => decision.id === id);
    return mine ? { ...left, waiting: add(queue, type, 1), samples: [mine.question, ...queue.samples], held: { ...queue.held, samples: queue.held.samples.filter((one) => one !== mine) } } : left;
  }
  const mine = queue.held.contradictions.find(({ decision }) => decision.id === id);
  return mine ? { ...left, waiting: add(queue, type, 1), contradictions: [mine.question, ...queue.contradictions], held: { ...queue.held, contradictions: queue.held.contradictions.filter((one) => one !== mine) } } : left;
}

export function reviewReducer(state: ReviewState, event: ReviewEvent): ReviewState {
  const { step } = state;
  const know = (id: number) => (state.saw.includes(id) ? state.saw : [...state.saw, id]);
  const doing = (one: Doing): ReviewState => ({ ...state, step: { name: "saving", doing: one } });
  switch (event.type) {
    case "picked":
      return { ...state, candidate: event.candidate };
    case "asked_for_proposal": {
      const question = asked(state);
      return question ? { ...state, saw: know(question.id) } : state;
    }
    case "answered": {
      const question = asked(state);
      if (!question || question.mark === null || !state.queue.can_answer || step.name === "saving") {
        return state;
      }
      const person = named(event.as) ? (question.candidates[state.candidate]?.who ?? null) : null;
      const mine: Answer = { type: "person", id: question.id, mark: question.mark, as: event.as, person, seconds: event.seconds ?? null };
      const { proposal } = question;
      // Whoever has read the proposal already knows that it differs.
      const differs = proposal !== null && !sawProposal(state, question) && !agrees(mine, proposal);
      return { ...state, step: differs ? { name: "compare", mine } : { name: "saving", doing: { decide: mine } } };
    }
    case "kept":
      return step.name === "compare" ? doing({ decide: step.mine }) : state;
    case "took_proposal": {
      const proposal = asked(state)?.proposal;
      if (step.name !== "compare" || !proposal || proposal.answer === "owner") {
        return state;
      }
      return doing({ decide: { ...step.mine, as: proposal.answer, person: named(proposal.answer) ? proposal.person_id : null } });
    }
    case "drafted":
      return { ...state, draft: { ...state.draft, ...event.draft } };
    case "sent":
      return step.name === "saving" || !state.queue.can_answer ? state : doing({ decide: event.decision });
    case "took_back":
      return step.name === "saving" ? state : doing({ takeBack: event.about });
    case "reopening":
      return { ...state, reopening: state.reopening === event.id ? null : event.id };
    case "skipped": {
      const rows = state.tab === "people" ? openPersons(state) : state.tab === "contradictions" ? openContradictions(state) : openSamples(state);
      const first = rows[0];
      return first ? { ...state, ...fresh, skipped: [...state.skipped.filter((id) => id !== first.id), first.id] } : state;
    }
    case "saved": {
      if (step.name !== "saving") {
        return state;
      }
      if ("decide" in step.doing) {
        const { decide } = step.doing;
        // From an answer on the proposal is known: also silence tells it.
        return { ...state, ...fresh, queue: hold(state.queue, decide), saw: decide.type === "person" ? know(decide.id) : state.saw };
      }
      const about = step.doing.takeBack;
      const queue = release(state.queue, about);
      // An answer taken back: its question stands there again, first in line. A line that was read changes nothing else.
      return queue.waiting === state.queue.waiting ? { ...state, step: ask, queue } : { ...state, ...fresh, queue, id: about?.id ?? null };
    }
    case "failed":
      return step.name === "saving" ? { ...state, step: { name: "failed", doing: step.doing, problem: event.problem } } : state;
    case "again":
      return step.name === "failed" ? doing(step.doing) : state;
    case "closed":
      return { ...state, step: ask };
    case "read":
      return read(state, event.queue, event.saw);
  }
}

/** New answers to the same questions. What the owner is at stays as it is, while its question still reads the same. */
function read(state: ReviewState, queue: ReviewQueue, saw: number[]): ReviewState {
  const next = { ...state, queue, saw, reopening: queue.persons.some((row) => row.id === state.reopening && row.status === "settled") ? state.reopening : null };
  if (state.step.name === "saving") {
    return next;
  }
  const first = (one: ReviewState): { id: number; mark?: string | null } | undefined =>
    one.tab === "people" ? asked(one) : one.tab === "contradictions" ? openContradictions(one)[0] : shownSample(one);
  const now = first(state);
  const still = { ...next, id: now?.id ?? null };
  const then = first(still);
  return now && then?.id === now.id && then.mark === now.mark ? still : { ...next, ...fresh };
}

/** How a settled question was answered by the owner. */
export const ownAnswer = (row: PersonReview): ReviewDecision | undefined => row.decisions.findLast((made) => made.by === "owner");

/** The answer to a contradiction as the command takes it. */
export function explained(one: { id: number; mark: string }, { verdict, whenA, whenB, reason }: Draft): ContradictionDecision {
  return { type: "contradiction", id: one.id, mark: one.mark, as: verdict, reason: flat(reason), ...(verdict === "explained" ? { when_a: flat(whenA), when_b: flat(whenB) } : {}) };
}

/** The shortest reason that the command takes. */
const SHORTEST = 3;
const sameWords = (a: string, b: string) => a.toLowerCase().split(/\s+/).join(" ") === b.toLowerCase().split(/\s+/).join(" ");

/** What is still missing before a contradiction can be settled; empty when nothing is. */
export function missing({ verdict, whenA, whenB, reason }: Draft): string[] {
  const [a, b] = [flat(whenA), flat(whenB)];
  return [
    verdict === "explained" && a === "" ? "when the first one is right" : "",
    verdict === "explained" && b === "" ? "when the second one is right" : "",
    verdict === "explained" && a !== "" && sameWords(a, b) ? "two different cases" : "",
    [...flat(reason)].length < SHORTEST ? "your reason" : "",
  ].filter(Boolean);
}
