import type { FshApi } from "../../src/contract/fsh";
import { ANSWERS } from "../../src/screens/review/watch";
import { createClient } from "../client";
import { answers, Walk } from "../types";
import { at, expect, live, terminal, test, type Board } from "./live";

// The answers of the client on the real commands, compared with the types that the screens are written
// against. The store has every row twice, once full and once with everything missing that may be missing.

const shapes = answers("src/contract/fsh.ts");
const { rows } = live;

/** Fields that this store cannot show, and why. */
const NOT_HERE = [
  /^improve\.gates/, // the record of a gate lies in fsh itself and not in a store, and there is none yet
  /^card\.merged_into$/, // a merged card is not shown under its own number
  /^stats\.support_estimate\./, // only a store of more than 4,000 cards; bench/dashboard.py has one
  /^graph\.more$/, // only more than 5,000 nodes
  /^reviews\.held\.\w+\[\]\.question\./, // the rows of `persons`, `contradictions` and `samples`, beside an answer
  /^questionsAbout\[\]\.decisions\[\]/, // these wait; what is settled has decisions, in `reviews`
  /^reviews\.contradictions\[\]\.when_[ab]$/, // the queue shows open ones, which have none; `contradictions` has both
];
/** An answer has a field for each category, and this store has cards in one: a form is unseen when it is so in all of them. */
const CATEGORIES = shapes["stats"]?.kind === "object" && shapes["stats"].fields["cards_by_category"]?.shape.kind === "object" ? Object.keys(shapes["stats"].fields["cards_by_category"].shape.fields) : [];
const unseenIn = (walk: Walk) => {
  const forms = Map.groupBy(walk.unseen(), (path) => path.split(".").map((part) => (CATEGORIES.includes(part.replace("[]", "")) ? "*" : part)).join("."));
  return [...forms].filter(([form, paths]) => !form.includes("*") || paths.length === CATEGORIES.length).map(([form]) => form);
};

async function everything(api: FshApi, look: (call: keyof FshApi, answer: Promise<{ data: unknown }>) => Promise<void>) {
  const alone = ["helper", "stats", "runs", "waiting", "gaps", "improve", "people", "sites", "queue", "sessions", "reviews"] as const;
  for (const call of alone) {
    await look(call, api[call]());
  }
  for (const text of ["breakout", "example", "rulebook", "Ada"]) {
    await look("search", api.search({ text, types: [], limit: 200 }));
    for (const type of ["cards", "persons", "contents", "skills"] as const) {
      await look("search", api.search({ text, types: [type], limit: 200 }));
    }
  }
  for (const id of [1, 2, 3, 4, rows.suspended]) {
    await look("card", api.card(id));
    await look("contradictions", api.contradictions(id));
    await look("timeline", api.timeline(`card:${id}`));
    if (id !== rows.suspended) {
      await look("graph", api.graph({ node: `card:${id}`, depth: 2, limit: 500 }));
    }
  }
  for (const id of [rows.person, rows.bare, "cleo-example"]) {
    await look("person", api.person(id));
    await look("personCards", api.personCards(id));
    await look("rulebook", api.rulebook(id));
    await look("questionsAbout", api.questionsAbout(id));
    await look("timeline", api.timeline(`person:${id}`));
    await look("graph", api.graph({ node: `person:${id}`, depth: 1, limit: 500 }));
  }
}

/** The storage of one browser. */
const storage = () => {
  const kept = new Map<string, string>();
  return { getItem: (name: string) => kept.get(name) ?? null, setItem: (name: string, value: string) => void kept.set(name, value), kept };
};

const clientOf = (board: Board, asksAs: Set<string>, own = storage()) =>
  createClient({
    place: { storage: () => own as unknown as Storage },
    fetch: (path, init) => fetch(`${at(board)}${path}`, init),
    key: () => Promise.resolve(board.key),
    onLocked: () => {
      throw new Error("the server does not know the key");
    },
    onAsksAs: (caller) => asksAs.add(caller),
  });

test("every answer is as the contract says, for the owner and for a program", async () => {
  const both = new Walk(shapes);
  const texts = { person: "", agent: "" };
  for (const who of ["person", "agent"] as const) {
    const asksAs = new Set<string>();
    await everything(clientOf(live[who], asksAs), async (call, answer) => {
      const { data } = await answer;
      both.look(call, data);
      texts[who] += JSON.stringify(data);
    });
    expect([...asksAs]).toEqual([who]);
  }
  // An answer on the list, one that has left it, and an answer of the owner in the store.
  const own = storage();
  const api = clientOf(live.person, new Set(), own);
  const look = async (call: keyof FshApi, answer: Promise<{ data: unknown }>) => both.look(call, (await answer).data);
  const { persons, contradictions } = (await api.reviews()).data;
  const [first, second] = persons.filter((row) => row.status === "owner");
  const [pair] = contradictions;
  await look("decide", api.decide({ type: "person", id: first?.id ?? 0, mark: first?.mark ?? "", as: "same", person: rows.person, seconds: 3 }));
  await look("decide", api.decide({ type: "person", id: second?.id ?? 0, mark: "0".repeat(12), as: "new", person: null, seconds: null }));
  await look("decide", api.decide({ type: "contradiction", id: pair?.id ?? 0, mark: pair?.mark ?? "", as: "explained", reason: "two moments", when_a: "before", when_b: "after" }));
  expect([...own.kept.keys()].every((name) => name.startsWith(ANSWERS))).toBe(true);
  const [sample] = (await api.reviews()).data.samples;
  await look("decide", api.decide({ type: "sample", id: sample?.id ?? 0, mark: sample?.mark ?? "", as: "wrong", cause: "quote", seconds: 9 }));
  await look("reviews", api.reviews());
  await look("takeBack", api.takeBack({ type: "person", id: second?.id ?? 0 }));
  const alone = await terminal<Board>("key", { who: "new" }); // where no helper runs, whatever the other tests do
  both.look("helper", (await clientOf(alone, new Set()).helper()).data);
  await terminal("stop", { port: alone.port });
  expect([...new Set(both.wrong)]).toEqual([]);
  // A field that nobody has seen with a value is one of which nothing is known.
  expect(unseenIn(both).filter((path) => !NOT_HERE.some((one) => one.test(path)))).toEqual([]);
  expect(texts.person).toContain(live.hidden);
  expect(texts.agent).not.toContain(live.hidden);
  expect(texts.person + texts.agent).not.toMatch(/[\u202a-\u202e\u2066-\u2069]|\\u00(0[0-7bcef]|1)/);
});
