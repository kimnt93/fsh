import type { SearchQuery } from "../src/contract/fsh";
import { clean, parse } from "./clean";
import { createClient } from "./client";

// What the client puts right between the commands and the contract. That the rest is as the types say is
// measured on the real commands: `make live` walks over them.

interface Asked {
  path: string;
  init: RequestInit;
}
const place = { storage: () => window.localStorage };
type Said = object | { status: number; error: object };

function client(answers: Record<string, Said | ((path: URL) => Said)>, key: string | null = "k") {
  const asked: Asked[] = [];
  const locked = vi.fn();
  const asksAs = vi.fn();
  const api = createClient({
    key: () => Promise.resolve(key),
    onLocked: locked,
    onAsksAs: asksAs,
    place,
    fetch: (path, init) => {
      asked.push({ path, init });
      const url = new URL(path, "http://x");
      const found = answers[url.pathname.slice("/api/".length)];
      const said = typeof found === "function" ? found(url) : (found ?? {});
      return "error" in said && "status" in said
        ? Promise.resolve(Response.json({ ok: false, error: said.error }, { status: said.status }))
        : Promise.resolve(Response.json({ ok: true, data: said, warnings: [], meta: { elapsed_ms: 7 } }, { headers: { "X-Fsh-Asks-As": "person" } }));
    },
  });
  return { api, asked, locked, asksAs };
}
const paths = (asked: Asked[]) => asked.map(({ path }) => path);

describe("a question", () => {
  it("carries the key in a header, never in its address, and nothing that is not needed", async () => {
    const { api, asked, asksAs } = client({ gaps: { gaps: [] } }, "secret");
    expect((await api.gaps()).meta.elapsed_ms).toBe(7);
    expect(asked[0]).toMatchObject({ path: "/api/gaps", init: { headers: { "X-Fsh-Key": "secret" }, cache: "no-store", credentials: "omit", redirect: "error" } });
    expect(asksAs).toHaveBeenCalledWith("person");
  });
  it("says what the command says when it fails", async () => {
    const { api, locked } = client({ card: { status: 404, error: { code: "NOT_FOUND", message: "card 9 not found", hint: null } } });
    await expect(api.card(9)).rejects.toMatchObject({ code: "NOT_FOUND", message: "card 9 not found" });
    expect(locked).not.toHaveBeenCalled();
  });
  it("tells the frame when the server does not know the key", async () => {
    const { api, asked, locked } = client({ stats: { status: 403, error: { code: "LOGIN_REQUIRED", message: "this page has no key" } } }, null);
    await expect(api.stats()).rejects.toMatchObject({ code: "LOGIN_REQUIRED" });
    expect(locked).toHaveBeenCalledOnce();
    expect(asked[0]?.init.headers).toEqual({});
  });
  it("names the command that helps when there is no server, and no word of the question", async () => {
    const api = createClient({ key: () => Promise.resolve("k"), onLocked: vi.fn(), onAsksAs: vi.fn(), place, fetch: () => Promise.reject(new TypeError("Failed to fetch /api/person?id=ada")) });
    await expect(api.person("ada")).rejects.toMatchObject({ code: "NO_SERVER", message: "the dashboard does not answer" });
  });
  it("does not wait forever, and is cancelled when the screen closes", async () => {
    vi.useFakeTimers();
    const timeouts = vi.spyOn(AbortSignal, "timeout").mockImplementation((ms) => {
      const control = new AbortController();
      setTimeout(() => control.abort(new DOMException("late", "TimeoutError")), ms);
      return control.signal;
    });
    const never = (_path: string, { signal }: RequestInit) => new Promise<Response>((_done, fail) => signal?.addEventListener("abort", () => fail(signal.reason as Error)));
    const api = createClient({ key: () => Promise.resolve("k"), onLocked: vi.fn(), onAsksAs: vi.fn(), place, fetch: never });
    const late = expect(api.runs()).rejects.toMatchObject({ code: "TIMEOUT" });
    await vi.advanceTimersByTimeAsync(61_000);
    await late;
    const control = new AbortController();
    const closed = expect(api.runs(control.signal)).rejects.toMatchObject({ name: "AbortError" });
    await vi.advanceTimersByTimeAsync(0);
    control.abort();
    await closed;
    timeouts.mockRestore();
    vi.useRealTimers();
  });
  it("says so when an answer cannot be read", async () => {
    const api = createClient({ key: () => Promise.resolve("k"), onLocked: vi.fn(), onAsksAs: vi.fn(), place, fetch: () => Promise.resolve(new Response("<html>")) });
    await expect(api.runs()).rejects.toMatchObject({ code: "INTERNAL", message: "the answer could not be read" });
  });
});

describe("a search", () => {
  const found = (url: URL) => {
    const type = url.searchParams.get("types");
    return { query: url.searchParams.get("q"), mode: "lexical", total: 1, results: [], facets: type === null ? { cards: 4, persons: 3, contents: 2, skills: 1 } : { cards: 0, persons: 0, contents: 0, skills: 0, [type]: 9 } };
  };
  const query = (more: Partial<SearchQuery> = {}): SearchQuery => ({ text: "sell & hold", types: [], limit: 20, ...more });

  it("gives its words and filters by name", async () => {
    const { api, asked } = client({ search: found });
    await api.search(query({ types: ["cards"], kind: "rule", evidence_min: "claimed", min_persons: 2 }));
    expect(paths(asked)).toEqual(["/api/search?q=sell+%26+hold&types=cards&limit=20&kind=rule&evidence-min=claimed&min-persons=2"]);
  });
  it("keeps the numbers of the other types while one is chosen, for the same words and filters only", async () => {
    const { api } = client({ search: found });
    await api.search(query());
    expect((await api.search(query({ types: ["cards"] }))).data.facets).toEqual({ cards: 9, persons: 3, contents: 2, skills: 1 });
    expect((await api.search(query({ types: ["persons"], limit: 40 }))).data.facets).toEqual({ cards: 9, persons: 9, contents: 2, skills: 1 });
    expect((await api.search(query({ types: ["cards"], kind: "rule" }))).data.facets).toEqual({ cards: 9 });
  });
  it("cuts words that are longer than the server takes, by whole characters", async () => {
    const { api, asked } = client({ search: found });
    await api.search(query({ text: `${"a".repeat(499)}😀😀\u0000` }));
    expect(new URL(asked[0]?.path ?? "", "http://x").searchParams.get("q")).toBe(`${"a".repeat(499)}😀`);
  });
});

describe("what the commands answer in another form", () => {
  it("the numbers of the scale: a list, and an estimate only when it is one", async () => {
    const stats = (looked_at: number) => client({ stats: { tables: {}, cards_by_support: { looked_at, of: 5000, bins: [{ from: 0, cards: 1 }] } } }).api.stats();
    expect((await stats(5000)).data).toMatchObject({ cards_by_support: [{ from: 0, cards: 1 }], support_estimate: null });
    expect((await stats(2000)).data.support_estimate).toEqual({ looked_at: 2000, of: 5000 });
  });
  it("the quotes of a card: the newest first, a taken-back one last with its day and reason", async () => {
    const one = { stance: "refines", counts: null, day_said: "2026-11-01" };
    const why = [{ ...one, citation_id: 1 }, { ...one, citation_id: 2, day_said: "2026-12-01", taken_back: "2026-12-02T00:00:00Z", taken_back_why: "satire" }, { ...one, citation_id: 3, day_said: "2026-11-05" }];
    const { data } = await client({ card: { why } }).api.card(1);
    expect(data.why.map((row) => row.citation_id)).toEqual([3, 1, 2]);
    expect(data.why.map((row) => row.stance)).toEqual(["supports", "supports", "supports"]);
    expect(data.why.map((row) => row.taken_back)).toEqual([null, null, { at: "2026-12-02T00:00:00Z", reason: "satire" }]);
  });
  it("what waits comes from the lists, one row each", async () => {
    const { api, asked } = client({ questions: { waiting: { open: 5, owner: 3 }, reviews: [] }, contradictions: { contradictions: [], counts: { open: 2, explained: 1, withdrawn: 4 } } });
    expect((await api.waiting()).data).toEqual({ for_the_owner: { person: 3, contradiction: 2, sample: 0 }, for_an_agent: 5, contradictions: { open: 2, explained: 1, withdrawn: 4 } });
    expect(paths(asked)).toEqual(["/api/helper", "/api/questions?status=owner&blind=yes&limit=1", "/api/contradictions?limit=1"]);
  });
  it("the contradictions of a card are without the withdrawn ones", async () => {
    const [a, b] = [{ id: 1 }, { id: 2 }];
    const { api } = client({ contradictions: { counts: {}, contradictions: [{ id: 1, state: "open", a, b }, { id: 2, state: "withdrawn", a, b }, { id: 3, state: "explained", when_a: "a", when_b: "b", a, b }] } });
    expect((await api.contradictions(1)).data).toMatchObject([{ id: 1, state: "open", when_a: null, when_b: null }, { id: 3, state: "explained", when_a: "a", when_b: "b" }]);
  });
  it("nobody without work, and no rulebook without an error", async () => {
    const { api } = client({ people: { persons: [{ id: "a", profession: null }] }, person: { id: "a", profession: null }, rulebook: { status: 404, error: { code: "NOT_FOUND", message: "none" } } });
    expect((await api.people()).data.persons[0]?.profession).toBe("other");
    expect((await api.person("a")).data.profession).toBe("other");
    expect((await api.rulebook("a")).data.skills).toEqual([]);
  });

  it("no months of a card that stands in no graph, and every other error stays one", async () => {
    const { api } = client({ timeline: { status: 404, error: { code: "NOT_FOUND", message: "card 5 is suspended, so it stands in no graph" } }, rulebook: { status: 500, error: { code: "INTERNAL", message: "no" } } });
    expect((await api.timeline("card:5")).data.months).toEqual([]);
    await expect(api.rulebook("a")).rejects.toMatchObject({ code: "INTERNAL" });
  });
  it("a question about one appearance or one page in the form of the others", async () => {
    const candidates = [{ who: "ada", known: { names: ["Ada"] } }];
    const reviews = [
      { id: 1, about: "appearance", mention: {}, cards: 2, candidates, appearance: { content_id: "web:1", role: "guest", title: "A talk", url: "https://a.example/" }, text: { around: "with Ada" }, mark: "a", proposal: null },
      { id: 2, about: "link", mention: { platform: "x", handle: "ada" }, cards: 0, candidates, link: { url: "https://ada.example/" }, mark: "b", proposal: null },
    ];
    const { data } = await client({ questions: { waiting: { open: 0, owner: 2 }, reviews } }).api.questionsAbout("ada");
    expect(data[0]).toMatchObject({ status: "owner", mention: { role: "guest" }, texts: 1, passage: "with Ada", page: null, examples: [{ title: "A talk" }], candidates: [{ speaks_for: [], speaks_against: [] }], decisions: [] });
    expect(data[1]).toMatchObject({ mention: { handle: "ada" }, texts: 0, passage: null, page: "https://ada.example/", examples: [] });
  });
  it("a graph without the sources, their lines, and them in its number", async () => {
    const node = (id: string) => ({ id, type: id.split(":")[0], label: id, value: null });
    const [nodes, edges] = [["person:a", "source:s", "card:1"].map(node), [{ a: "person:a", b: "source:s", kind: "owns", n: 1 }, { a: "person:a", b: "card:1", kind: "said", n: 1 }]];
    const graph = (more: object) => client({ graph: { nodes, edges, cut: false, total: 3, ...more } }).api.graph({ node: "person:a", depth: 1, limit: 500 });
    expect((await graph({})).data).toEqual({ nodes: [nodes[0], nodes[2]], edges: [edges[1]], cut: false, total: 2 });
    expect((await graph({ total: 5000, more: true })).data.total).toBe(5000);
  });
  it("a login that has ended is another thing than none", async () => {
    const sites = [{ site: "a" }, { site: "b", login_ends: null, why: "its login has ended: ask the user: log in there" }, { site: "c", login_ends: "2027-01-14" }, { site: "d", login_ends: null, why: "a check" }];
    const { data } = await client({ sites: { sites, open: [] } }).api.sites();
    expect(data.sites).toEqual([
      { site: "a", login_ends: null, login_over: false },
      { site: "b", login_ends: null, login_over: true, why: "its login has ended" },
      { site: "c", login_ends: "2027-01-14", login_over: false },
      { site: "d", login_ends: null, login_over: true, why: "a check" },
    ]);
  });
  it("asks nothing for what is not measured yet", async () => {
    const { api, asked } = client({});
    expect((await api.improve()).data).toMatchObject({ periods: [], broken: [] });
    expect(asked).toEqual([]);
  });
  it("stores no judged card: there is no command for it yet", async () => {
    const { api, asked } = client({});
    await expect(api.decide({ type: "sample", id: 1, as: "right", cause: null })).rejects.toMatchObject({ code: "UNSUPPORTED" });
    expect(asked).toEqual([]);
  });
});

describe("the words of strangers", () => {
  it("lose what turns or hides their neighbours, and nothing else", () => {
    expect(clean("a\u0000b\u001bc\u007fd\u0085e\u202ef\u2066g")).toBe("a b c d e f g");
    expect(clean("tab\tline\r\nשלום 日本 é 😀 \u200f")).toBe("tab\tline\r\nשלום 日本 é 😀 \u200f");
  });
  it("lose it everywhere in an answer: in the names of an object, and where half a character stands", () => {
    expect(parse('{"a\\u202e":["x\\u0007",{"b\\u2069c":"\\ud83d"}],"n":1,"z":null}')).toEqual({ "a ": ["x ", { "b c": "\ufffd" }], n: 1, z: null });
    expect(parse('"\\ud83d\\ude00"')).toBe("😀");
  });
});
