import { MOST_SECONDS } from "./commands";

// How long a question has stood before the owner, and whether they know what the agent has proposed. Both
// outlive a reload, so loading the page again gives no second first look. This browser keeps them, or the
// page alone where the browser keeps nothing.

/** Everything about answers that a browser keeps begins with this; another tab hears of a change. */
export const ANSWERS = "fsh-answers";
const PLACES = { person: `${ANSWERS}-watch`, sample: `${ANSWERS}-watch-cards` };
/** The newest questions; an older first look is longer ago than counts. */
const MOST_KEPT = 500;

interface Look {
  id: number;
  mark: string;
  /** Milliseconds since 1970: good across a reload, wrong when somebody sets the clock. */
  at: number;
  /** The proposal has been on the screen, or the answer has told it. */
  saw: boolean;
  /** So it was when the question still read another way. The new one hides it again, and its time does not count. */
  knew: boolean;
}

export interface Question {
  id: number;
  mark: string | null;
}

export interface Clocks {
  wall: () => number;
  /** Never set back; starts anew with each page. */
  page: () => number;
}

const isLook = (one: unknown): one is Look => {
  const { id, mark, at, saw, knew } = (one ?? {}) as Partial<Look>;
  return typeof id === "number" && typeof mark === "string" && Number.isFinite(at) && typeof saw === "boolean" && typeof knew === "boolean";
};

export class Watch {
  private readonly storage: () => Storage;
  private readonly clocks: Clocks;
  private readonly place: string;
  /** Of this page: they win over what the browser keeps, but for a proposal seen in another tab. */
  private readonly own = new Map<number, Look & { began: number }>();

  /** `of`: a card has a number of its own, which a question about a person can have, too. */
  constructor(storage: () => Storage, clocks: Clocks = { wall: () => Date.now(), page: () => performance.now() }, of: keyof typeof PLACES = "person") {
    this.storage = storage;
    this.clocks = clocks;
    this.place = PLACES[of];
  }

  /** The question is on the screen. Only the first time counts, until it reads another way. */
  look({ id, mark }: Question): void {
    if (mark === null || this.own.get(id)?.mark === mark) {
      return;
    }
    const kept = this.kept();
    const before = kept.find((one) => one.id === id);
    const at = this.clocks.wall();
    const known = before?.mark === mark ? before : { id, mark, at, saw: false, knew: before !== undefined && (before.saw || before.knew) };
    const gone = Math.min(Math.max(at - known.at, 0), MOST_SECONDS * 1000);
    this.own.set(id, { ...known, began: this.clocks.page() - gone });
    if (known !== before) {
      this.keep([...kept.filter((one) => one.id !== id), known]);
    }
  }

  /** The owner knows now what the agent has proposed. */
  see(question: Question): void {
    this.look(question);
    const own = this.own.get(question.id);
    if (own && !own.saw) {
      own.saw = true;
      const { began, ...look } = own;
      this.keep([...this.kept().filter((one) => one.id !== own.id), look]);
    }
  }

  saw({ id, mark }: Question): boolean {
    return [this.own.get(id), ...this.kept()].some((one) => one?.id === id && one.mark === mark && one.saw);
  }

  /** Whole seconds since the first look, at most 300. Null: they knew the proposal before this answer. */
  seconds(question: Question): number | null {
    this.look(question);
    const own = this.own.get(question.id);
    if (own?.knew || this.saw(question)) {
      return null;
    }
    const began = own?.began ?? this.clocks.page();
    return Math.min(MOST_SECONDS, Math.max(0, Math.floor((this.clocks.page() - began) / 1000)));
  }

  private kept(): Look[] {
    try {
      const said = JSON.parse(this.storage().getItem(this.place) ?? "[]") as unknown;
      return Array.isArray(said) ? said.filter(isLook) : [];
    } catch {
      return [];
    }
  }

  private keep(looks: Look[]): void {
    try {
      this.storage().setItem(this.place, JSON.stringify(looks.slice(-MOST_KEPT)));
    } catch {
      // This page remembers it while it is open.
    }
  }
}
