// @vitest-environment node
import { emptyWorld, largeWorld, readyWorld } from "../src/mocks/sets";
import { createStore, type Store } from "../src/mocks/store";
import { answers, Walk } from "./types";

// The walk itself: it reads the real contract, passes what fits, and is red when a field goes missing or is null.

const shapes = answers("src/contract/fsh.ts");
const card = (change: (card: Record<string, unknown>) => void) => {
  const walk = new Walk(shapes);
  const own = structuredClone(createStore(readyWorld()).card(40)) as unknown as Record<string, unknown>;
  change(own);
  walk.look("card", own);
  return walk.wrong;
};

function everything(store: Store): [string, unknown][] {
  const id = store.people().persons[0]?.id;
  const cards = [40, 9, 45, 46].flatMap((number) => {
    try {
      return [["card", store.card(number)], ["timeline", store.timeline(`card:${number}`)], ["contradictions", store.contradictions(number)]] as [string, unknown][];
    } catch {
      return [];
    }
  });
  const person: [string, unknown][] =
    id === undefined ? [] : [["person", store.person(id)], ["personCards", store.personCards(id)], ["rulebook", store.rulebook(id)], ["questionsAbout", store.questionsAbout(id)], ["graph", store.graph({ node: `person:${id}`, depth: 1, limit: 500 })]];
  const alone = (["helper", "stats", "runs", "waiting", "gaps", "improve", "people", "sites", "queue", "sessions", "reviews"] as const).map((call): [string, unknown] => [call, store[call]()]);
  return [...alone, ...cards, ...person, ["search", store.search({ text: "breakout", types: [], limit: 200 })]];
}

describe("the walk over the types", () => {
  it("knows every call of the contract", () => {
    expect(Object.keys(shapes)).toHaveLength(21);
  });
  it.each([
    ["ready", readyWorld],
    ["empty", emptyWorld],
    ["large", largeWorld],
  ])("finds nothing wrong in the invented store %s", (_name, world) => {
    const walk = new Walk(shapes);
    for (const [call, data] of everything(createStore(world()))) {
      walk.look(call, data);
    }
    expect(walk.wrong).toEqual([]);
  });
  it("is red when a command drops a field", () => {
    expect(card((own) => delete own["support"])).toEqual(["card.support: missing"]);
    expect(card((own) => delete (own["support"] as { value?: number }).value)).toEqual(["card.support.value: missing"]);
  });
  it("is red when a command answers null where the type says that it cannot, and only there", () => {
    expect(card((own) => (own["subject"] = null))).toEqual(["card.subject: null, not a text"]);
    expect(card((own) => (own["horizon"] = null))).toEqual([]);
  });
  it("is red for a word, a number and a list that the type does not know", () => {
    expect(card((own) => (own["kind"] = "poem"))).toEqual(['card.kind: "poem" is none of its forms']);
    expect(card((own) => (own["id"] = "40"))).toEqual(["card.id: string, not a number"]);
    expect(card((own) => (own["terms"] = "breakout"))).toEqual(["card.terms: string, not a list"]);
    expect(card((own) => ((own["why"] as { person: { role: unknown } }[])[0] = { person: { role: 1 } } as never))).toContain("card.why[].person.role: number is none of its forms");
  });
  it("names the fields that it has never seen with a value", () => {
    const walk = new Walk(shapes);
    walk.look("helper", { running: false, why: "x" });
    expect(walk.unseen()).toEqual(expect.arrayContaining(["helper.up_sec", "card.subject"]));
    expect(walk.unseen()).not.toContain("helper.why");
  });
});
