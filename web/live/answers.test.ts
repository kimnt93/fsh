import type { Contradiction, ContradictionDecision, FshApi, PersonDecision, SampleDecision } from "../src/contract/fsh";
import { Answers, markOf, readKept, type AnswerPlace } from "./answers";
import { createClient } from "./client";

// The list of answers in this browser: what a new reading of the questions makes of it, and that no answer
// is lost without a word or goes to another question.

const HOME = "/invented/fsh";
const mark = (letter: string) => letter.repeat(12);
const candidate = { who: "ada-example", known: { names: ["Ada Example"] }, speaks_for: ["similar name (10)"], speaks_against: [] };
const question = (id: number, more: object = {}) => ({ id, about: "mention", mention: { name: `Voice ${id}` }, cards: 1, texts: 1, examples: [], candidates: [candidate], mark: mark("a"), proposal: null, ...more });
const answer = (id: number, more: Partial<PersonDecision> = {}): PersonDecision => ({ type: "person", id, mark: mark("a"), as: "same", person: "ada-example", seconds: 9, ...more });
const pair = (id: number, more: object = {}) => {
  const side = (card: number) => ({ id: card, kind: "rule", claim: `claim ${card}`, conditions: [], support: { value: 50 } });
  return { id, state: "open", since: "2026-12-01", days: 3, by: "agent", reason: "one buys, one sells", a: side(1), b: side(2), ...more };
};
const apart = (id: number, more: Partial<ContradictionDecision> = {}): ContradictionDecision => ({ type: "contradiction", id, mark: markOf(pair(id) as unknown as Contradiction), as: "withdrawn", reason: "none", ...more });

const card = (id: number, more: object = {}) => ({ id, card: { id: id % 100, subject: `Card ${id}`, claim: "IF a THEN b" }, quote: "a", person: null, title: null, link: null, day_said: "2026-12-01", mark: mark("c"), ...more });
const judged = (id: number, more: Partial<SampleDecision> = {}): SampleDecision => ({ type: "sample", id, mark: mark("c"), as: "wrong", cause: "quote", seconds: 9, ...more });

interface Store {
  owner: ReturnType<typeof question>[];
  settled: object[];
  pairs: ReturnType<typeof pair>[];
  cards: ReturnType<typeof card>[];
  said: ReturnType<typeof card>[];
  home: string;
  caller: "person" | "agent";
}

function browser(change: Partial<Store> = {}, place: AnswerPlace = { storage: () => window.localStorage }) {
  const store: Store = { owner: [question(12), question(13), question(14)], settled: [], pairs: [pair(7)], cards: [card(4711), card(4712), card(4713)], said: [], home: HOME, caller: "person", ...change };
  const asked: string[] = [];
  const say = (path: string): object => {
    const url = new URL(path, "http://x");
    const [status, limit] = [url.searchParams.get("status") ?? "open", Number(url.searchParams.get("limit"))];
    if (url.pathname === "/api/helper") {
      return { running: true, home: store.home };
    }
    if (url.pathname === "/api/contradictions") {
      const rows = store.pairs.filter((row) => status === "any" || row.state === status);
      return { contradictions: rows.slice(0, limit), counts: { open: store.pairs.filter((row) => row.state === "open").length } };
    }
    if (url.pathname === "/api/samples") {
      return { waiting: store.cards.length, reviews: (status === "settled" ? store.said : store.cards).slice(0, limit), next: { cards_missing: 40, day: "2026-12-08" } };
    }
    return { waiting: { open: 0, owner: store.owner.length }, reviews: (status === "owner" ? store.owner : store.settled).slice(0, limit) };
  };
  const open = (): FshApi =>
    createClient({
      key: () => Promise.resolve("k"),
      onLocked: vi.fn(),
      onAsksAs: vi.fn(),
      place,
      fetch: (path) => {
        asked.push(path);
        return Promise.resolve(Response.json({ ok: true, data: say(path) }, { headers: { "X-Fsh-Asks-As": store.caller } }));
      },
    });
  return { store, asked, open, api: open() };
}
const held = async (api: FshApi) => (await api.reviews()).data.held.persons.map(({ decision }) => decision.id);

beforeEach(() => window.localStorage.clear());

describe("DSH-R11: the page asks for no word of an agent before the owner has answered", () => {
  it("DSH-R11: every question about people that waits is asked blind, on every screen", async () => {
    const { api, asked } = browser();
    await Promise.all([api.waiting(), api.reviews(), api.questionsAbout("ada-example"), api.people(), api.person("ada-example"), api.graph({ node: "person:ada-example", depth: 1, limit: 500 })].map((one) => one.catch(() => undefined)));
    const questions = asked.filter((path) => path.startsWith("/api/questions")).map((path) => new URL(path, "http://x").searchParams);
    expect(questions).toHaveLength(4);
    expect(questions.filter((one) => one.get("status") !== "settled").map((one) => one.get("blind"))).toEqual(["yes", "yes", "yes"]);
    expect(questions.filter((one) => one.get("status") === "settled").map((one) => one.get("by"))).toEqual(["owner"]);
  });
});

describe("an answer on the list", () => {
  it("takes its question out of every count and list, and stays over a reload", async () => {
    const { api, open } = browser();
    await api.decide(answer(12));
    const { data } = await open().reviews();
    expect(data.held.persons).toMatchObject([{ decision: answer(12), question: { id: 12, mention: { name: "Voice 12" } } }]);
    expect([data.waiting.person, data.persons.map((row) => row.id), data.dropped]).toEqual([2, [13, 14], []]);
    expect((await api.waiting()).data.for_the_owner.person).toBe(2);
    expect((await api.questionsAbout("ada-example")).data.map((row) => row.id)).toEqual([13, 14]);
    await api.takeBack({ type: "person", id: 12 });
    expect((await api.waiting()).data.for_the_owner.person).toBe(3);
  });
  it("leaves it without a word when the owner's answer stands in the store, whoever typed it", async () => {
    const { api, store } = browser();
    await api.decide(answer(12));
    await api.decide(answer(13));
    store.owner = store.owner.slice(1);
    store.settled = [question(12, { status: "settled", decisions: [{ answer: "not_same", by: "owner" }] })];
    expect((await api.waiting()).data.for_the_owner.person).toBe(1); // before Review was read: 13 is held, 12 waits no longer
    const { data } = await api.reviews();
    expect([data.held.persons.map(({ decision }) => decision.id), data.dropped, data.waiting.person]).toEqual([[13], [], 1]);
    expect(data.persons.filter((row) => row.status === "settled").map((row) => [row.id, row.decisions[0]?.answer])).toEqual([[12, "not-same"]]);
  });
  it("leaves it with a line when the question reads another way now, until that line was read or a new answer is there", async () => {
    const { api, store, open } = browser();
    await api.decide(answer(12));
    await api.decide(answer(13));
    store.owner = store.owner.map((row) => (row.id < 14 ? { ...row, mark: mark("b") } : row));
    const changed = [12, 13].map((id) => ({ about: { type: "person", id }, why: "changed" }));
    const { data } = await api.reviews();
    expect([data.held.persons, data.dropped, data.waiting.person, data.persons.map((row) => row.id)]).toEqual([[], changed, 3, [12, 13, 14]]);
    expect((await open().reviews()).data.dropped).toEqual(changed);
    await api.takeBack({ type: "person", id: 12 });
    await api.decide(answer(13, { mark: mark("b") }));
    expect((await api.reviews()).data).toMatchObject({ dropped: [], held: { persons: [{ decision: { id: 13 } }] } });
  });
  it("leaves it with another line when the question is settled in another way, or gone", async () => {
    const { api, store } = browser();
    await api.decide(answer(12));
    store.owner = store.owner.slice(1);
    expect((await api.reviews()).data.dropped).toEqual([{ about: { type: "person", id: 12 }, why: "settled" }]);
  });
  it("is found behind the first 200 questions, too", async () => {
    const { api, store, asked } = browser();
    await api.decide(answer(12));
    store.owner = [...Array.from({ length: 250 }, (_, index) => question(1000 + index)), question(12)];
    const { data } = await api.reviews();
    expect([data.held.persons.length, data.dropped, data.waiting.person]).toEqual([1, [], 250]);
    expect(asked.filter((path) => path.includes("limit=9999"))).toHaveLength(1);
  });
  it("is stored between the two questions of one reading, and that is no line", async () => {
    const { store, asked, api } = browser();
    await api.decide(answer(12));
    const settled = question(12, { status: "settled", decisions: [] });
    store.owner = store.owner.slice(1);
    const original = asked.push.bind(asked);
    asked.push = (path) => {
      if (path.includes("limit=9999")) {
        store.settled = [settled];
      }
      return original(path);
    };
    expect((await api.reviews()).data).toMatchObject({ dropped: [], held: { persons: [] } });
  });
  it("about two cards goes the same way: held, stored, changed", async () => {
    const { api, store } = browser({ pairs: [pair(7), pair(8), pair(9)] });
    for (const id of [7, 8, 9]) {
      await api.decide(apart(id));
    }
    expect((await api.waiting()).data.for_the_owner.contradiction).toBe(0);
    store.pairs = [pair(7, { state: "withdrawn", by: "owner" }), pair(8, { reason: "another one" }), pair(9, { state: "explained", by: "agent" })];
    const { data } = await api.reviews();
    expect(data.held.contradictions).toEqual([]);
    expect(data.dropped).toEqual([{ about: { type: "contradiction", id: 8 }, why: "changed" }, { about: { type: "contradiction", id: 9 }, why: "settled" }]);
    expect(data.contradictions.map((row) => row.id)).toEqual([8]);
  });
  it("about a card goes the same way: held, taken back, stored, changed, gone", async () => {
    const { api, store, open } = browser();
    for (const one of [judged(4711), judged(4712, { as: "right", cause: null }), judged(4713, { as: "unclear", cause: null, seconds: null })]) {
      await api.decide(one);
    }
    const before = (await open().reviews()).data;
    expect(before.held.samples).toMatchObject([{ decision: judged(4711), question: { card: { subject: "Card 4711" } } }, { decision: { id: 4712 } }, { decision: { id: 4713 } }]);
    expect([before.waiting.sample, before.samples, before.next_sample]).toEqual([0, [], { cards_missing: 40, day: "2026-12-08" }]);
    expect((await api.waiting()).data.for_the_owner).toEqual({ person: 3, contradiction: 1, sample: 0 });
    await api.takeBack({ type: "sample", id: 4711 });
    expect((await api.reviews()).data).toMatchObject({ waiting: { sample: 1 }, samples: [{ id: 4711 }], held: { samples: [{ decision: { id: 4712 } }, { decision: { id: 4713 } }] } });
    await api.decide(judged(4711));
    store.said = [card(4711)];
    store.cards = [card(4712, { mark: mark("d") })];
    const { data } = await api.reviews();
    expect(data.held.samples).toEqual([]);
    expect(data.dropped).toEqual([{ about: { type: "sample", id: 4712 }, why: "changed" }, { about: { type: "sample", id: 4713 }, why: "settled" }]);
    expect(data.samples.map((row) => row.id)).toEqual([4712]);
  });
  it("about a card and about a person with the same number are two", async () => {
    const { api } = browser({ cards: [card(12)] });
    await api.decide(answer(12));
    await api.decide(judged(12));
    await api.takeBack({ type: "person", id: 12 });
    expect((await api.reviews()).data).toMatchObject({ held: { persons: [], samples: [{ decision: { id: 12 } }] }, waiting: { person: 3, sample: 0 } });
  });
  it("a card that the command cannot take is refused before anything is kept", async () => {
    const { api } = browser();
    for (const wrong of [judged(4711, { cause: null }), judged(4711, { as: "right" }), judged(4711, { mark: "c" }), judged(4711, { seconds: 301 })]) {
      await expect(api.decide(wrong)).rejects.toMatchObject({ code: "VALIDATION_ERROR" });
    }
    expect((await api.reviews()).data.held.samples).toEqual([]);
  });
  it("keeps its question when only the numbers of the two cards have moved", () => {
    const [now, later] = [pair(7), pair(7, { days: 9, a: { ...pair(7).a, support: { value: 61 } } })].map((row) => markOf(row as unknown as Contradiction));
    expect(later).toBe(now);
    expect(markOf(pair(7, { reason: "x" }) as unknown as Contradiction)).not.toBe(now);
  });
});

describe("what could go wrong with it", () => {
  it("two windows: the second answer to a question is refused, the same one twice is one, and both windows see one list", async () => {
    const { open } = browser();
    const [here, there] = [open(), open()];
    await here.decide(answer(12));
    await there.decide(answer(12));
    await there.decide(answer(13));
    await expect(there.decide(answer(12, { as: "new", person: null }))).rejects.toMatchObject({ code: "CONFLICT" });
    expect(await held(here)).toEqual([12, 13]);
  });
  it("two windows at the same moment: one after the other, where the browser can do that", async () => {
    let last: Promise<unknown> = Promise.resolve();
    const request = vi.fn((_name: string, run: () => unknown) => (last = last.then(run)));
    const { open } = browser({}, { storage: () => window.localStorage, locks: { request } as unknown as LockManager });
    await Promise.all([open().decide(answer(12)), open().decide(answer(13)), open().decide(answer(14))]);
    expect(request).toHaveBeenCalledTimes(3);
    expect(await held(open())).toEqual([12, 13, 14]);
  });
  it("holds 20 answers and says so at the next", async () => {
    const { api } = browser({ owner: Array.from({ length: 21 }, (_, index) => question(index + 1)) });
    for (let id = 1; id <= 20; id += 1) {
      await api.decide(answer(id));
    }
    await expect(api.decide(answer(21))).rejects.toMatchObject({ code: "CONFLICT", message: "the list holds 20 answers" });
    expect(await held(api)).toHaveLength(20);
  });
  it("another store behind the same address: each has its own list, and the old one is there when it comes back", async () => {
    const { store, open } = browser();
    await open().decide(answer(12));
    store.home = "/somewhere/else";
    expect((await open().reviews()).data).toMatchObject({ held: { persons: [] }, dropped: [] });
    store.home = HOME;
    expect(await held(open())).toEqual([12]);
  });
  it.each([
    ["forbidden", { storage: () => { throw new DOMException("no", "SecurityError"); } }],
    ["full", { storage: () => ({ getItem: () => null, setItem: () => { throw new DOMException("full", "QuotaExceededError"); } }) as unknown as Storage }],
  ])("a browser whose storage is %s: the answer is refused with a reason, and the questions are there", async (_why, place) => {
    const { api } = browser({}, place);
    await expect(api.decide(answer(12))).rejects.toMatchObject({ code: "INTERNAL", message: "this browser does not keep the list of your answers" });
    expect((await api.reviews()).data).toMatchObject({ waiting: { person: 3 }, held: { persons: [] } });
  });
  it("a list that cannot be read, or has the form of another version: a line says so until it was read", async () => {
    for (const text of ["{", "[]", '{"form":2,"persons":[]}', '{"form":1}', JSON.stringify({ form: 1, persons: [{ ...answer(12), person: "ada example" }], contradictions: [], dropped: [] })]) {
      window.localStorage.setItem(`fsh-answers:${HOME}`, text);
      const { api, open } = browser();
      expect((await api.reviews()).data).toMatchObject({ held: { persons: [] }, dropped: [{ about: null, why: "unreadable" }] });
      await api.takeBack(null);
      expect((await open().reviews()).data.dropped).toEqual([]);
    }
  });
  it("one answer that is out of form does not take the others with it", () => {
    const rows = [answer(12), { ...answer(13), seconds: 301 }, answer(12, { as: "new", person: null }), { ...answer(14), id: "14" }];
    expect(readKept(JSON.stringify({ form: 1, persons: rows, contradictions: [apart(7)], dropped: [{ about: null, why: "poem" }] }))).toEqual({ persons: [answer(12)], contradictions: [apart(7)], samples: [], dropped: [{ about: null, why: "unreadable" }] });
    const cards = [judged(4711), judged(4712, { as: "right" }), judged(4711, { as: "right", cause: null })];
    expect(readKept(JSON.stringify({ form: 1, persons: [], contradictions: [], samples: cards, dropped: [] }))).toMatchObject({ samples: [judged(4711)], dropped: [{ about: null, why: "unreadable" }] });
  });
  it("a list from before the page took answers about cards is whole", () => {
    expect(readKept(JSON.stringify({ form: 1, persons: [answer(12)], contradictions: [], dropped: [] }))).toEqual({ persons: [answer(12)], contradictions: [], samples: [], dropped: [] });
  });
  it("a person whom the command cannot name is refused before anything is kept", async () => {
    const { api } = browser();
    await expect(api.decide(answer(12, { person: "Ada'; id" }))).rejects.toMatchObject({ code: "VALIDATION_ERROR" });
    expect(await held(api)).toEqual([]);
  });
  it("below an agent program: no answers, and the list of the owner is neither shown nor changed", async () => {
    const { store, open } = browser();
    await open().decide(answer(12));
    const before = window.localStorage.getItem(`fsh-answers:${HOME}`);
    store.caller = "agent";
    store.owner = [];
    const api = open();
    expect((await api.reviews()).data).toMatchObject({ can_answer: false, held: { persons: [], contradictions: [], samples: [] }, dropped: [] });
    expect((await api.waiting()).data.for_the_owner.person).toBe(0);
    await expect(api.decide(judged(4711))).rejects.toMatchObject({ code: "UNSUPPORTED" });
    await expect(api.decide(answer(13))).rejects.toMatchObject({ code: "UNSUPPORTED" });
    await expect(api.takeBack({ type: "person", id: 12 })).rejects.toMatchObject({ code: "UNSUPPORTED" });
    expect(window.localStorage.getItem(`fsh-answers:${HOME}`)).toBe(before);
  });
  it("a change that says nothing new is not written", async () => {
    const own = new Answers({ storage: () => window.localStorage }, HOME);
    await own.change((kept) => kept);
    expect(window.localStorage).toHaveLength(0);
  });
});
