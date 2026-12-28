import { CommandError } from "../contract/fsh";
import { createMockApi } from "./api";
import { emptyWorld, largeWorld, readyWorld, wilson } from "./sets";
import { createStore } from "./store";

// The invented store adds up: the same data on every run, and the numbers that docs/support.md says.

const store = createStore(readyWorld());

describe("the sets", () => {
  it("are the same on every run", () => {
    expect(readyWorld()).toEqual(readyWorld());
    expect(largeWorld()).toEqual(largeWorld());
  });

  it("hold what the screens show first", () => {
    const { tables, cards_by_support: bins } = store.stats();
    expect(tables).toMatchObject({ knowledge_cards: 136, persons: 12, contents: 17 });
    expect(bins.reduce((sum, bin) => sum + bin.cards, 0)).toBe(136);
    expect(store.card(40).subject).toBe("Sell part of a breakout early, trail the rest with the ten-day average");
  });

  it("have no card without a text and no quote after today", () => {
    for (const { id } of readyWorld().cards) {
      const { why } = store.card(id);
      expect(why.length).toBeGreaterThan(0);
      expect(why.every((one) => one.day_said <= "2026-12-01")).toBe(true);
    }
  });

  it("tell one story about a site, wherever it stands", () => {
    const sites = new Map(store.sites().sites.map((site) => [site.site, site]));
    for (const { site, since } of store.improve().broken) {
      expect(sites.get(site)).toMatchObject({ state: "on", steps_used: 0 });
      const read = store.sessions().sessions.filter((session) => session.site === site && session.started_at >= since);
      expect(read.map((session) => session.result)).toEqual(["not_readable"]);
    }
    // An ended login stops its site.
    const ended = store.sites().sites.filter((site) => site.login_ends !== null && site.login_ends < "2026-12-01");
    expect(ended.map((site) => [site.site, site.state])).toEqual([["linkedin", "stopped"]]);
  });

  it("start empty", () => {
    const empty = createStore(emptyWorld());
    expect(empty.people().persons).toEqual([]);
    expect(empty.sites().sites.every((site) => site.state === "off" && site.login_ends === null)).toBe(true);
  });

  it("have the most a graph answers with", () => {
    const graph = createStore(largeWorld()).graph({ node: "term:breakout", depth: 2, limit: 500 });
    expect(graph).toMatchObject({ total: 5000, more: true, cut: true });
    expect(new Set(graph.nodes.map((node) => node.id)).size).toBe(500);
    const ids = new Set(graph.nodes.map((node) => node.id));
    expect(graph.edges.every((edge) => ids.has(edge.a) && ids.has(edge.b))).toBe(true);
    // One step around the same term: only what touches it.
    const near = createStore(largeWorld()).graph({ node: "term:breakout", depth: 1, limit: 500 });
    expect(near).toMatchObject({ total: 91, cut: false });
    expect(near.nodes).toHaveLength(91);
    expect(near.edges.every((edge) => edge.a === "term:breakout" || edge.b === "term:breakout")).toBe(true);
  });
});

describe("support", () => {
  it("is what its parts add up to, on every card", () => {
    for (const { id } of readyWorld().cards) {
      const { support, parts } = store.card(id);
      const sum = (side: "for" | "against") => parts.filter((part) => part.side === side).reduce((all, part) => all + part.weight, 0);
      expect([support.for, support.against]).toEqual([sum("for"), sum("against")]);
      expect(support.value).toBe(Math.floor((100 * (10 + support.for)) / (20 + support.for + support.against)));
      const people = parts.map((part) => part.person?.id ?? null);
      expect(new Set(people).size).toBe(people.length);
    }
  });

  it("counts the people of an open contradiction on the other side", () => {
    expect(store.card(40).parts.filter((part) => part.through_card === 41).map((part) => part.side)).toEqual(["against", "against"]);
    expect(store.card(46).parts.some((part) => part.through_card !== null)).toBe(false);
  });

  it("ends the timeline at the number of today", () => {
    expect(store.timeline("card:40").months.at(-1)?.support).toBe(store.card(40).support.value);
  });
});

describe("search", () => {
  const all = { types: [], limit: 20 };
  it("finds by words, marks them, and leaves small words alone", () => {
    const { results } = store.search({ ...all, text: "sell a breakout" });
    expect(results[0]?.id).toBe("40");
    expect(results.some((hit) => /«(a|and|at|above)»/i.test(hit.snippet))).toBe(false);
  });
  it("counts every type, also when only one is shown", () => {
    const { facets, results } = store.search({ ...all, types: ["persons"], text: "breakout" });
    expect(facets.cards).toBeGreaterThan(0);
    expect(new Set(results.map((hit) => hit.type))).toEqual(new Set(["persons"]));
  });
  it("narrows the cards", () => {
    const { results } = store.search({ ...all, types: ["cards"], text: "breakout", min_persons: 2, category: "trade_management" });
    expect(results.length).toBeGreaterThan(0);
    expect(results.every((hit) => hit.meta.category === "trade_management" && (hit.meta.persons ?? 0) >= 2)).toBe(true);
  });
});

describe("a decision", () => {
  const same = { type: "person", id: 112, mark: "0".repeat(12), as: "same", person: "ilse-verhoorn", seconds: 9 } as const;
  it("waits on the list, holds against a second one, and can be taken back", () => {
    const own = createStore(readyWorld());
    own.decide(same);
    expect(own.reviews()).toMatchObject({ waiting: { person: 2 }, held: { persons: [{ decision: same, question: { id: 112 } }] } });
    expect(() => own.decide(same)).toThrow(CommandError);
    expect(() => own.decide({ ...same, id: 5 })).toThrow("not found");
    own.takeBack({ type: "person", id: 112 });
    expect(own.reviews()).toEqual(createStore(readyWorld()).reviews());
  });
});

describe("the mock API", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("answers after its delay", async () => {
    const answer = createMockApi({ store, latencyMs: 60 }).card(40);
    await vi.advanceTimersByTimeAsync(60);
    expect((await answer).meta.elapsed_ms).toBe(60);
  });
  it("cancels", async () => {
    const control = new AbortController();
    const answer = createMockApi({ store }).card(40, control.signal);
    control.abort();
    await expect(answer).rejects.toMatchObject({ name: "AbortError" });
  });
  it("fails like the command: a thing that is not there, and a failure on purpose", async () => {
    const missing = expect(createMockApi({ store }).card(99_999)).rejects.toMatchObject({ code: "NOT_FOUND" });
    await vi.runAllTimersAsync();
    await missing;
    const api = createMockApi({ store, failure: (answer) => (answer === 0 ? new CommandError("INTERNAL", "no") : undefined) });
    const first = expect(api.stats()).rejects.toMatchObject({ code: "INTERNAL" });
    await vi.runAllTimersAsync();
    await first;
    const second = expect(api.stats()).resolves.toBeDefined();
    await vi.runAllTimersAsync();
    await second;
  });
});

it("works out the interval of Wilson", () => {
  expect(wilson(18, 20)).toEqual({ low: 69.9, high: 97.2 });
});
