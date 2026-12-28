import { CommandError } from "../contract/fsh";
import { largeWorld, readyWorld } from "../mocks/sets";
import { createStore } from "../mocks/store";
import { claimLines, day, daysBetween, duration, placeOf, shellWord, sideOf } from "./format";
import { startControls } from "./graph/GraphView";
import { countLine, picture, since, ties, visible } from "./graph/state";
import { loadReducer, loading, problemOf } from "./load";
import { filterPeople, others } from "./people/state";
import { missing, openPersons, reviewReducer, settledPersons, startReview, undo, type ReviewEvent, type ReviewState } from "./review/state";
import { queryOf, readSearch, searchAddress, searchReducer, startSearch } from "./search/state";
import { commandFor, type Row } from "./sources/state";

const store = createStore(readyWorld());

describe("how things are written", () => {
  it("cuts a claim before the words of its grammar and loses nothing", () => {
    const claim = "IF breakout position AND price above ma_20 THEN HOLD full position UNTIL first close below ma_20";
    expect(claimLines(claim).map((line) => line.word)).toEqual(["IF", "AND", "THEN", "UNTIL"]);
    for (const { id } of readyWorld().cards) {
      const text = store.card(id).claim;
      expect(claimLines(text).map((line) => `${line.word} ${line.text}`.trim()).join(" ")).toBe(text);
    }
    expect(claimLines("shares TENDS TO fall")).toEqual([{ word: "", text: "shares TENDS TO fall" }]);
  });
  it("writes days, times and places", () => {
    expect(day("2026-11-03T10:00:00Z")).toBe("3 Nov 2026");
    expect(daysBetween("2026-12-01T09:00:00Z", "2026-12-06")).toBe(5);
    expect(duration(5025)).toBe("1 h 23 min");
    expect(placeOf({ segment_seq: 0, start_sec: 5025 })).toBe("at 1:23:45");
    expect(placeOf({ segment_seq: 0, start_sec: 65 })).toBe("at 1:05");
    expect(placeOf({ segment_seq: 0, page: 14 })).toBe("page 14");
    expect(placeOf({ segment_seq: 0 })).toBeNull();
  });
  it("puts 50 and a card without a quote on no side", () => {
    expect([null, 49, 50, 51].map(sideOf)).toEqual(["none", "against", "none", "for"]);
  });
  it("quotes a text for a terminal, whatever it holds", () => {
    expect(shellWord("why $(rm x) `y`")).toBe("'why $(rm x) `y`'");
    expect(shellWord("don't")).toBe("'don'\\''t'");
    expect(shellWord("a\nb")).toBe("'a b'");
  });
});

describe("loading", () => {
  it("is slow only while it loads", () => {
    expect(loadReducer(loading, { type: "slow" })).toEqual({ status: "loading", slow: true });
    const ready = loadReducer<number>(loading, { type: "loaded", data: 1 });
    expect(loadReducer(ready, { type: "slow" })).toBe(ready);
  });
  it("offers another try only where it can help", () => {
    expect(problemOf(new CommandError("NOT_FOUND", "x")).retry).toBe(false);
    expect(problemOf(new CommandError("INTERNAL", "x")).retry).toBe(true);
    expect(problemOf(new TypeError("secret detail")).message).not.toContain("secret");
  });
});

describe("the search", () => {
  const answer = { result: store.search({ text: "breakout", types: [], limit: 20 }), elapsed: 60 };
  it("keeps the old answer while the next one is on its way", () => {
    const first = searchReducer(searchReducer(startSearch(), { type: "typed", text: "breakout" }), { type: "answered", answer });
    const next = searchReducer(searchReducer(first, { type: "typed", text: "breakout s" }), { type: "asked" });
    expect(next).toMatchObject({ busy: "yes", answer });
  });
  it("starts again when the field is empty", () => {
    const first = searchReducer(startSearch("breakout"), { type: "answered", answer });
    expect(searchReducer(first, { type: "typed", text: " " }).answer).toBeNull();
  });
  it("goes into an address and out of it", () => {
    const { filters } = startSearch("", { type: "cards", persons: "2" });
    const address = searchAddress("sell & hold", filters);
    expect(address).toBe("/search?q=sell+%26+hold&type=cards&persons=2");
    expect(queryOf(readSearch(address.slice("/search".length)))).toEqual({ text: "sell & hold", types: ["cards"], limit: 20, min_persons: 2 });
  });
});

describe("judging a person", () => {
  const start = (tab: "people" | "settled" = "people") => startReview(store.reviews(), tab);
  const play = (state: ReviewState, ...events: ReviewEvent[]) => events.reduce(reviewReducer, state);

  it("saves at once when the agent says the same", () => {
    const { step } = play(start(), { type: "answered", as: "same" });
    expect(step).toEqual({ name: "saving", decision: { type: "person", id: 112, as: "same", person: "ilse-verhoorn", saw_proposal: false } });
  });

  it("shows the proposal before it saves when the two differ", () => {
    const differs = play(start(), { type: "skipped" }, { type: "answered", as: "same" });
    expect(differs.step.name).toBe("compare");
    expect(play(differs, { type: "kept" }).step).toMatchObject({ name: "saving", decision: { id: 109, as: "same", saw_proposal: false } });
    expect(play(differs, { type: "took_proposal" }).step).toMatchObject({ name: "saving", decision: { id: 109, as: "no-person", person: null, saw_proposal: true } });
  });

  it("asks nothing twice of somebody who has read the proposal, and says so in the answer", () => {
    const { step } = play(start(), { type: "skipped" }, { type: "asked_for_proposal" }, { type: "answered", as: "same" });
    expect(step).toMatchObject({ name: "saving", decision: { saw_proposal: true } });
  });

  it("goes on to the next question, and back to this one when the answer is taken back", () => {
    const before = start();
    const saved = play(before, { type: "answered", as: "same" }, { type: "saved" });
    expect(openPersons(saved)[0]?.id).toBe(109);
    expect(saved.queue.waiting.person).toBe(2);
    const decision = saved.saved?.decision;
    if (!decision) {
      throw new Error("nothing was saved");
    }
    const back = play(saved, { type: "sent", decision: undo(decision) }, { type: "saved" });
    expect(back.queue).toEqual(before.queue);
    expect(openPersons(back)[0]?.id).toBe(112);
  });

  it("opens an older answer again", () => {
    const state = start("settled");
    const old = settledPersons(state)[0];
    const back = play(state, { type: "sent", decision: { type: "person", id: old?.id ?? 0, as: "reopen", person: null, saw_proposal: false } }, { type: "saved" });
    expect(settledPersons(back)).toEqual([]);
    expect(back.queue.waiting.person).toBe(4);
  });

  it("takes no second answer while the first is being saved, and keeps the question when it fails", () => {
    const saving = play(start(), { type: "answered", as: "same" });
    expect(play(saving, { type: "answered", as: "new" })).toBe(saving);
    const failed = play(saving, { type: "failed", problem: problemOf(new CommandError("INTERNAL", "x")) });
    expect(openPersons(failed)[0]?.id).toBe(112);
    expect(play(failed, { type: "again" }).step).toEqual(saving.step);
  });

  it("wants both cases and a reason before a contradiction is explained", () => {
    const { draft } = start();
    expect(missing(draft)).toHaveLength(3);
    expect(missing({ ...draft, verdict: "withdrawn", reason: "they speak of two things" })).toEqual([]);
  });
});

describe("the command beside a site", () => {
  const next = (more: Partial<Row>) =>
    commandFor({ site: "x", state: "off", hosts: ["x.com"], login: "needed", steps_used: 0, steps_limit: 20, login_ends: null, ...more }, "2026-12-01");
  const bringsLogin = { text: "fsh site import x cookies.txt", note: "Export the cookies of this site in your browser, then type" };
  it("imports a login where one is missing or has ended, and says that this turns the site on", () => {
    expect(next({})).toMatchObject(bringsLogin);
    expect(next({ state: "stopped", login_ends: "2026-11-19" })).toMatchObject(bringsLogin);
    expect(next({}).also).toContain("turns the site on");
  });
  it("is another one where the login is not what is missing", () => {
    expect(next({ state: "stopped", login_ends: "2027-01-14" }).text).toBe("fsh site resume x");
    expect(next({ login: "if asked" }).text).toBe("fsh site on x");
    expect(next({ state: "on", login_ends: "2027-01-14" }).text).toBe("fsh site off x");
  });
});

describe("the graph", () => {
  it("opens at one step", () => {
    expect(startControls.depth).toBe("1");
  });
  const graph = store.graph({ node: "card:40", depth: 1, limit: 500 });
  it("keeps the node in the middle when its kind is off", () => {
    expect(visible(graph, ["person"]).nodes.map((node) => node.type)).toEqual(expect.arrayContaining(["card", "person"]));
    expect(visible(graph, []).nodes.map((node) => node.id)).toEqual(["card:40"]);
  });
  it("colors only who agrees and who disagrees", () => {
    const { edges } = picture(graph.nodes, graph.edges);
    expect(edges).toHaveLength(graph.edges.length);
    expect(edges.filter((edge) => edge.side !== "none").length).toBe(graph.edges.filter((edge) => ["agrees", "disagrees", "contradicts"].includes(edge.kind)).length);
  });
  it("says what touches a node from its side", () => {
    expect(ties("card:40", graph.nodes, graph.edges).find((tie) => tie.other.id === "person:marit-solvang-reyes")?.verb).toBe("is said by");
  });
  it("does not count further than 5,000", () => {
    expect(countLine(createStore(largeWorld()).graph({ node: "term:breakout", depth: 2, limit: 500 }))).toBe("500 of more than 5,000 nodes");
    expect(countLine(graph)).toBe(`${graph.nodes.length} nodes`);
  });
  it("counts a period back from today", () => {
    expect(since("quarter", "2026-12-01")).toBe("2026-09-01");
    expect(since("all", "2026-12-01")).toBeUndefined();
  });
});

describe("people", () => {
  const rows = store.people().persons;
  it("are found without capitals and accents, by name, work or firm", () => {
    expect(filterPeople(rows, "ILSE")).toHaveLength(1);
    expect(filterPeople(rows, "portfolio harkwell").map((row) => row.id)).toEqual(["tobin-harkwell"]);
    expect(filterPeople(rows.slice(0, 1).map((row) => ({ ...row, canonical_name: "Zoë Ångström" })), "zoe angstrom")).toHaveLength(1);
  });
  it("who agree and disagree stand once each", () => {
    const { nodes, edges } = store.graph({ node: "person:ilse-verhoorn", depth: 1, limit: 500 });
    const all = others("ilse-verhoorn", edges, new Map(nodes.map((node) => [node.id, node.label])));
    expect(new Set(all.map((one) => one.id)).size).toBe(all.length);
    expect(all[0]?.disagrees).toBeGreaterThan(0);
  });
});
