import type { ContradictionDecision, PersonDecision, SampleDecision } from "../../contract/fsh";
import { shellWord } from "../format";

// What the owner pastes into a terminal. The page itself saves nothing. No words of a stranger stand in
// any of these: only numbers, marks, ids in their fixed form, and what the owner has typed.

/** As many answers as one command takes. */
export const MOST_ANSWERS = 20;

const PERSON = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const MARK = /^[0-9a-f]{12}$/;
/** No longer counts, however long the question stood there. */
export const MOST_SECONDS = 300;
const ANSWERS: readonly string[] = ["same", "not-same", "new", "no-person"];

const isTime = (seconds: number | null) => seconds === null || (Number.isInteger(seconds) && seconds >= 0 && seconds <= MOST_SECONDS);
const isAbout = (id: number, mark: string) => Number.isSafeInteger(id) && id > 0 && MARK.test(mark);
const after = (seconds: number | null) => (seconds === null ? "" : `/${seconds}`);

/** One answer as `fsh persons review --answers` reads it; null when it cannot be written in that form. */
export function answerWord({ id, mark, as, person, seconds }: PersonDecision): string | null {
  // Each part by itself: in one piece a person named `a/1` would read as `a` and one second.
  const named = as === "same" || as === "not-same";
  const parts = isAbout(id, mark) && ANSWERS.includes(as) && (named ? PERSON.test(person ?? "") : person === null);
  return parts && isTime(seconds) ? `${id}.${mark}=${as}${named ? `:${person}` : ""}${after(seconds)}` : null;
}

const CAUSES: readonly string[] = ["quote", "condition", "person", "worthless"];

/** One answer about a card as `fsh review decide --type sample --answers` reads it; null when it cannot be written in that form. */
export function cardWord({ id, mark, as, cause, seconds }: SampleDecision): string | null {
  const parts = isAbout(id, mark) && (as === "wrong" ? CAUSES.includes(cause ?? "") : (as === "right" || as === "unclear") && cause === null);
  return parts && isTime(seconds) ? `${id}.${mark}=${as}${cause === null ? "" : `:${cause}`}${after(seconds)}` : null;
}

const listed = (words: (string | null)[]) => `'${words.filter((word) => word !== null).join(" ")}'`;

/** All answers about people in one command. */
export const answersCommand = (decisions: readonly PersonDecision[]) => `fsh persons review --answers ${listed(decisions.map(answerWord))}`;

/** All answers about cards in one command. */
export const cardsCommand = (decisions: readonly SampleDecision[]) => `fsh review decide --type sample --answers ${listed(decisions.map(cardWord))}`;

export const contradictionCommand = ({ id, as, reason, when_a, when_b }: ContradictionDecision) =>
  [
    `fsh review decide ${id} --type contradiction --as ${as} --reason=${shellWord(reason)}`,
    ...(as === "explained" ? [`--when-a=${shellWord(when_a ?? "")} --when-b=${shellWord(when_b ?? "")}`] : []),
  ].join(" ");

export const reopenCommand = (id: number) => `fsh review decide ${id} --as reopen --reason='taken back on the page Review'`;
