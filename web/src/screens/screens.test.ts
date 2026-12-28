import { CommandError } from "../contract/fsh";
import { largeWorld, readyWorld } from "../mocks/sets";
import { createStore } from "../mocks/store";
import { claimLines, day, daysBetween, duration, placeOf, shellWord, sideOf, word } from "./format";
import { startControls } from "./graph/GraphView";
import { countLine, picture, since, ties, visible } from "./graph/state";
import { loadReducer, loading, problemOf } from "./load";
import { filterPeople, others } from "./people/state";
import { asked, explained, missing, openPersons, reviewReducer, settledPersons, startReview, type ReviewEvent, type ReviewState } from "./review/state";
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
  it("writes a name in a command so that a shell takes it as a name", () => {
    expect(["ada-example", "person:ada", "example.net"].map(word)).toEqual(["ada-example", "person:ada", "example.net"]);
    expect(["a b", "x;id", "$(id)", "-x", "", "a'"].map(word)).toEqual(["'a b'", "'x;id'", "'$(id)'", "'-x'", "''", "'a'\\'''"]);
  });
  it("quotes a text for a terminal, whatever it holds", () => {
    expect(shellWord("why $(rm x) `y`")).toBe("'why $(rm x) `y`'");
    expect(shellWord("don't")).toBe("'don'\\''t'");
    expect(shellWord("a\\b")).toBe("'a'\\\\'b'");
    expect(shellWord("a\r\nb\u202ec")).toBe("'a b c'");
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
  const same: ReviewEvent = { type: "answered", as: "same", seconds: 34 };
  const markOf = (id: number) => store.reviews().persons.find((row) => row.id === id)?.mark ?? null;

  it("puts an answer on the list at once when the agent says the same, with its question, its mark and its seconds", () => {
    const { step } = play(start(), same);
    expect(step).toEqual({ name: "saving", doing: { decide: { type: "person", id: 112, mark: markOf(112), as: "same", person: "ilse-verhoorn", seconds: 34 } } });
  });

  it("shows the proposal before it goes on when the two differ, and either answer keeps its seconds", () => {
    const differs = play(start(), { type: "skipped" }, same);
    expect(differs.step.name).toBe("compare");
    expect(play(differs, { type: "kept" }).step).toMatchObject({ name: "saving", doing: { decide: { id: 109, as: "same", seconds: 34 } } });
    expect(play(differs, { type: "took_proposal" }).step).toMatchObject({ name: "saving", doing: { decide: { id: 109, as: "no-person", person: null, seconds: 34 } } });
  });

  it("asks nothing twice of somebody who has read the proposal", () => {
    const { step } = play(start(), { type: "skipped" }, { type: "asked_for_proposal" }, { type: "answered", as: "same", seconds: null });
    expect(step).toMatchObject({ name: "saving", doing: { decide: { seconds: null } } });
  });

  it("goes on to the next question, and back to this one when the answer is taken back; the proposal is known from then on", () => {
    const before = start();
    const held = play(before, same, { type: "saved" });
    expect(openPersons(held)[0]?.id).toBe(109);
    expect(held.queue.waiting.person).toBe(2);
    expect(held.queue.held.persons).toMatchObject([{ decision: { id: 112 }, question: { id: 112 } }]);
    const back = play(held, { type: "took_back", about: { type: "person", id: 112 } }, { type: "saved" });
    expect(back.queue).toEqual(before.queue);
    expect(asked(back)?.id).toBe(112);
    expect(back.saw).toEqual([112]);
  });

  it("shows the way back of a settled answer, and changes nothing itself", () => {
    const state = start("settled");
    const shown = play(state, { type: "reopening", id: settledPersons(state)[0]?.id ?? 0 });
    expect(shown.reopening).toBe(97);
    expect(shown.queue).toBe(state.queue);
    expect(play(shown, { type: "read", queue: { ...state.queue, persons: [] }, saw: [] }).reopening).toBeNull();
  });

  it("takes no second answer while the first is being kept, and keeps the question when it fails", () => {
    const saving = play(start(), same);
    expect(play(saving, { type: "answered", as: "new" })).toBe(saving);
    const failed = play(saving, { type: "failed", problem: problemOf(new CommandError("INTERNAL", "x")) });
    expect(openPersons(failed)[0]?.id).toBe(112);
    expect(play(failed, { type: "again" }).step).toEqual(saving.step);
  });

  it("asks nothing more while the list is full", () => {
    const queue = store.reviews();
    const [one] = play(start(), same, { type: "saved" }).queue.held.persons;
    const persons = Array.from({ length: 20 }, () => one).filter((row) => row !== undefined);
    const full = startReview({ ...queue, held: { ...queue.held, persons } }, "people");
    expect(asked(full)).toBeUndefined();
    expect(play(full, same)).toBe(full);
  });

  it("takes no answer below a program", () => {
    const state = startReview({ ...store.reviews(), can_answer: false }, "people");
    expect(play(state, same)).toBe(state);
    expect(play(state, { type: "sent", decision: { type: "contradiction", id: 1, mark: "a", as: "withdrawn", reason: "none" } })).toBe(state);
  });

  describe("when the questions are read again", () => {
    const read = (state: ReviewState, change: (queue: ReturnType<typeof store.reviews>) => void, saw: number[] = []) => {
      const queue = structuredClone(state.queue);
      change(queue);
      return play(state, { type: "read", queue, saw });
    };
    it("the owner goes on with the question that is on the screen, wherever it stands in the list now", () => {
      const at109 = play(start(), { type: "skipped" }, { type: "drafted", draft: { reason: "half a word" } });
      const after = read(at109, (queue) => queue.persons.reverse());
      expect(asked(after)?.id).toBe(109);
      expect(after.draft).toEqual(at109.draft);
    });
    it("a comparison ends when its question reads another way, and the answer to the old one is not kept", () => {
      const differs = play(start(), { type: "skipped" }, same);
      expect(read(differs, () => undefined).step).toEqual(differs.step);
      const changed = read(differs, (queue) => queue.persons.forEach((row) => (row.mark = `${row.mark?.slice(1)}0`)));
      expect(changed.step.name).toBe("ask");
      expect(changed.candidate).toBe(0);
    });
    it("a question that reads another way hides its proposal again", () => {
      const shown = play(start(), { type: "asked_for_proposal" });
      expect(read(shown, (queue) => queue.persons.forEach((row) => (row.mark = "0".repeat(12)))).saw).toEqual([]);
    });
  });

  it("wants two cases and a reason before a contradiction is explained, as the command does", () => {
    const { draft } = start();
    expect(missing(draft)).toHaveLength(3);
    expect(missing({ ...draft, verdict: "withdrawn", reason: "they speak of two things" })).toEqual([]);
    expect(missing({ ...draft, verdict: "withdrawn", reason: " \u200b a\n" })).toEqual(["your reason"]);
    expect(missing({ ...draft, whenA: "Far above  it", whenB: "far above it", reason: "two moments" })).toEqual(["two different cases"]);
    expect(explained({ id: 7, mark: "m" }, { ...draft, whenA: " a\nb ", whenB: "c", reason: "two\tmoments" })).toEqual({ type: "contradiction", id: 7, mark: "m", as: "explained", reason: "two moments", when_a: "a b", when_b: "c" });
  });
});

describe("the command beside a site", () => {
  const next = (more: Partial<Row>) =>
    commandFor({ site: "x", state: "off", hosts: ["x.com"], login: "needed", steps_used: 0, steps_limit: 20, login_ends: null, login_over: false, ...more }, "2026-12-01");
  const bringsLogin = { text: "fsh site import x cookies.txt", note: "Export the cookies of this site in your browser, then type" };
  it("imports a login where one is missing or has ended, and says that this turns the site on", () => {
    expect(next({})).toMatchObject(bringsLogin);
    expect(next({ state: "stopped", login_ends: "2026-11-19" })).toMatchObject(bringsLogin);
    expect(next({}).also).toContain("turns the site on");
    expect(next({ state: "on", login: "if asked", login_over: true })).toEqual(bringsLogin);
    expect(next({ state: "stopped", login: "if asked", login_over: true })).toMatchObject(bringsLogin);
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
