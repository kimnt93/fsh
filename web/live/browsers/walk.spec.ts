import type { FshApi } from "../../src/contract/fsh";
import { createClient } from "../client";
import { answers, Walk } from "../types";
import { at, expect, live, terminal, test, type Board } from "./live";

// The answers of the client on the real commands, compared with the types that the screens are written
// against. The store has every row twice, once full and once with everything missing that may be missing.

const shapes = answers("src/contract/fsh.ts");
const { rows } = live;

/** Fields that no command can fill yet: they wait for the packages that bring the command. */
const NOT_YET = [/^improve\./, /^reviews\.samples\[\]\./, /^decide\./];
/** Fields that this store cannot show, and why. */
const NOT_HERE = [
  /^card\.merged_into$/, // a merged card is not shown under its own number
  /^stats\.support_estimate\./, // only a store of more than 4,000 cards; bench/dashboard.py has one
  /^graph\.more$/, // only more than 5,000 nodes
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

const clientOf = (board: Board, asksAs: Set<string>) =>
  createClient({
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
  const alone = await terminal<Board>("key", { who: "new" }); // where no helper runs, whatever the other tests do
  both.look("helper", (await clientOf(alone, new Set()).helper()).data);
  await terminal("stop", { port: alone.port });
  expect([...new Set(both.wrong)]).toEqual([]);
  // A field that nobody has seen with a value is one of which nothing is known.
  expect(unseenIn(both).filter((path) => ![...NOT_YET, ...NOT_HERE].some((one) => one.test(path)))).toEqual([]);
  expect(texts.person).toContain(live.hidden);
  expect(texts.agent).not.toContain(live.hidden);
  expect(texts.person + texts.agent).not.toMatch(/[\u202a-\u202e\u2066-\u2069]|\\u00(0[0-7bcef]|1)/);
});
