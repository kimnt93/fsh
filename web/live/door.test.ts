import { Door, isKeyEvent, type Browser } from "./door";

// The key and its link: the code leaves the address first, whatever happens then.

const KEY = "the-key";
interface Tried {
  door: Door;
  asked: { path: string; init: RequestInit; address: string }[];
  address: () => string;
  stored: Map<string, string>;
}

function door(hash: string, answer: () => Promise<Response>, options: { stored?: string; storage?: boolean } = {}): Tried {
  const location = { hash, pathname: "/search", search: "?q=a" };
  const stored = new Map(options.stored === undefined ? [] : [["fsh-key", options.stored]]);
  const asked: Tried["asked"] = [];
  const address = () => `${location.pathname}${location.search}${location.hash}`;
  const web: Browser = {
    location,
    history: { state: null, replaceState: (_state, _title, to) => (location.hash = new URL(String(to), "http://x").hash) },
    storage: () => {
      if (options.storage === false) {
        throw new DOMException("storage is off", "SecurityError");
      }
      return { getItem: (name: string) => stored.get(name) ?? null, setItem: (name: string, value: string) => stored.set(name, value) } as unknown as Storage;
    },
    fetch: (path, init) => {
      asked.push({ path, init, address: address() });
      return answer();
    },
  };
  return { door: new Door(web), asked, address, stored };
}
const key = () => Promise.resolve(Response.json({ key: KEY }));
const refused = () => Promise.resolve(Response.json({ ok: false }, { status: 403 }));

describe("the link of the terminal", () => {
  it("gives the key once, and its code is gone before the request", async () => {
    const tried = door("#code=abc", key);
    expect(tried.door.enter()).toBe(true);
    expect(tried.address()).toBe("/search?q=a");
    expect(await tried.door.key()).toBe(KEY);
    expect(tried.asked).toHaveLength(1);
    expect(tried.asked[0]).toMatchObject({ path: "/api/open", address: "/search?q=a", init: { method: "POST", headers: { "X-Fsh-Code": "abc" }, referrerPolicy: "no-referrer", credentials: "omit" } });
    expect(tried.stored.get("fsh-key")).toBe(KEY);
  });
  it.each([
    ["there is no server", () => Promise.reject(new TypeError("no"))],
    ["the answer is no JSON", () => Promise.resolve(new Response("<html>"))],
    ["it was used", refused],
  ])("leaves the address without its code, also when %s", async (_why, answer) => {
    const tried = door("#code=abc", answer);
    tried.door.enter();
    expect(tried.address()).toBe("/search?q=a");
    expect(await tried.door.key()).toBeNull();
  });
  it("says that it was used, unless there is an older key to try", async () => {
    const without = door("#code=abc", refused);
    without.door.enter();
    await without.door.key();
    expect(without.door.why()).toBe("used-link");
    const older = door("#code=abc", refused, { stored: "older" });
    older.door.enter();
    expect(await older.door.key()).toBe("older");
  });
  it("works in a browser that stores nothing, until the page is closed", async () => {
    const tried = door("#code=abc", key, { storage: false });
    tried.door.enter();
    expect(await tried.door.key()).toBe(KEY);
  });
  it("asks nothing without a code, and says that there is no key", async () => {
    const tried = door("#content", key);
    expect(tried.door.enter()).toBe(false);
    expect(tried.address()).toBe("/search?q=a#content");
    expect(await tried.door.key()).toBeNull();
    expect(tried.door.why()).toBe("no-key");
    expect(tried.asked).toEqual([]);
  });
  it("reads the key anew for each question, and hears of one from another tab", async () => {
    const tried = door("", key, { stored: "one" });
    expect(await tried.door.key()).toBe("one");
    tried.stored.set("fsh-key", "two");
    expect(await tried.door.key()).toBe("two");
    expect(isKeyEvent(new StorageEvent("storage", { key: "fsh-key", newValue: "two" }))).toBe(true);
    expect(isKeyEvent(new StorageEvent("storage", { key: "fsh-key", newValue: null }))).toBe(false);
    expect(isKeyEvent(new StorageEvent("storage", { key: "else", newValue: "two" }))).toBe(false);
  });
});
