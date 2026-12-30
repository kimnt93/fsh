import { CommandError, type Contradiction, type ContradictionDecision, type Dropped, type PersonDecision, type SampleDecision } from "../src/contract/fsh";
import { answerWord, cardWord, MOST_ANSWERS } from "../src/screens/review/commands";
import { ANSWERS } from "../src/screens/review/watch";

// The answers that wait for the terminal, in this browser: one list for each home folder of fsh, because
// another store can stand behind the same address tomorrow. Nothing leaves the list without a word: what
// is not stored by then stays as a line until the owner has read it.

export interface Kept {
  persons: PersonDecision[];
  contradictions: ContradictionDecision[];
  samples: SampleDecision[];
  dropped: Dropped[];
}

type Row = Record<string, unknown>;
/** Of the form below; another one is not guessed at. */
const FORM = 1;
const empty = (): Kept => ({ persons: [], contradictions: [], samples: [], dropped: [] });
const UNREADABLE: Dropped = { about: null, why: "unreadable" };

const isRow = (one: unknown): one is Row => typeof one === "object" && one !== null && !Array.isArray(one);
const isId = (one: unknown): one is number => Number.isSafeInteger(one) && (one as number) > 0;
const isText = (one: unknown): one is string => typeof one === "string";
const isSeconds = (one: unknown) => one === null || (Number.isInteger(one) && (one as number) >= 0 && (one as number) <= 300);

const isPerson = (one: unknown): one is PersonDecision =>
  isRow(one) && one["type"] === "person" && isId(one["id"]) && isText(one["mark"]) && isText(one["as"]) && (one["person"] === null || isText(one["person"])) && isSeconds(one["seconds"]) && answerWord(one as unknown as PersonDecision) !== null;

const isContradiction = (one: unknown): one is ContradictionDecision => {
  if (!isRow(one) || one["type"] !== "contradiction" || !isId(one["id"]) || !isText(one["mark"]) || !isText(one["reason"])) {
    return false;
  }
  return one["as"] === "explained" ? isText(one["when_a"]) && isText(one["when_b"]) : one["as"] === "withdrawn";
};

const isSample = (one: unknown): one is SampleDecision =>
  isRow(one) && one["type"] === "sample" && isId(one["id"]) && isText(one["mark"]) && isText(one["as"]) && (one["cause"] === null || isText(one["cause"])) && isSeconds(one["seconds"]) && cardWord(one as unknown as SampleDecision) !== null;

const isDropped = (one: unknown): one is Dropped => {
  if (!isRow(one) || !["changed", "settled", "unreadable"].includes(String(one["why"]))) {
    return false;
  }
  const { about } = one;
  return about === null || (isRow(about) && ["person", "contradiction", "sample"].includes(String(about["type"])) && isId(about["id"]));
};

/** The list of this text. Whatever is not in its form is named as lost, and nothing else of the list goes with it. */
export function readKept(text: string | null): Kept {
  if (text === null) {
    return empty();
  }
  let said: unknown;
  try {
    said = JSON.parse(text);
  } catch {
    return { ...empty(), dropped: [UNREADABLE] };
  }
  if (!isRow(said) || said["form"] !== FORM) {
    return { ...empty(), dropped: [UNREADABLE] };
  }
  const list = (name: string) => (Array.isArray(said[name]) ? (said[name] as unknown[]) : [null]);
  const once = <T extends { id: number }>(rows: T[]) => rows.filter((row, at) => rows.findIndex((one) => one.id === row.id) === at);
  const persons = once(list("persons").filter(isPerson)).slice(0, MOST_ANSWERS);
  const contradictions = once(list("contradictions").filter(isContradiction)).slice(0, MOST_ANSWERS);
  // A list from before the page took answers about cards has none.
  const cards = said["samples"] === undefined ? [] : list("samples");
  const samples = once(cards.filter(isSample)).slice(0, MOST_ANSWERS);
  const dropped = list("dropped").filter(isDropped);
  const lost = persons.length < list("persons").length || contradictions.length < list("contradictions").length || samples.length < cards.length;
  return { persons, contradictions, samples, dropped: lost && !dropped.some((one) => one.about === null) ? [...dropped, UNREADABLE] : dropped };
}

type Locks = Pick<LockManager, "request">;

/** Of a browser; a test gives something else. */
export interface AnswerPlace {
  storage: () => Storage;
  /** Two windows change the list one after the other. */
  locks?: Locks | undefined;
}

export class Answers {
  private readonly place: AnswerPlace;
  private readonly name: string;

  constructor(place: AnswerPlace, home: string) {
    this.place = place;
    this.name = `${ANSWERS}:${home}`;
  }

  read(): Kept {
    let text: string | null;
    try {
      text = this.place.storage().getItem(this.name);
    } catch {
      return empty(); // a browser that keeps nothing took no answer either
    }
    return readKept(text);
  }

  /** Rejects when the browser does not keep the list: then nothing has changed. */
  async change(how: (kept: Kept) => Kept): Promise<Kept> {
    const now = () => {
      const kept = this.read();
      const next = how(kept);
      if (next !== kept) {
        try {
          this.place.storage().setItem(this.name, JSON.stringify({ form: FORM, ...next }));
        } catch {
          throw new CommandError("INTERNAL", "this browser does not keep the list of your answers", "allow this page to store data, or answer in a terminal with `fsh persons review`");
        }
      }
      return next;
    };
    const { locks } = this.place;
    return locks ? await locks.request(this.name, now) : now();
  }
}

/** What tells a contradiction from the same one with another card, claim or reason in it. The numbers of its cards may move. */
export function markOf({ id, a, b, reason, since }: Pick<Contradiction, "id" | "a" | "b" | "reason" | "since">): string {
  let hash = 0xcbf29ce484222325n; // FNV-1a over 64 bits: it finds a change, it protects nothing
  for (const byte of new TextEncoder().encode(JSON.stringify([id, a.id, a.claim, a.conditions, b.id, b.claim, b.conditions, reason, since]))) {
    hash = ((hash ^ BigInt(byte)) * 0x100000001b3n) & 0xffffffffffffffffn;
  }
  return hash.toString(16).padStart(16, "0");
}
