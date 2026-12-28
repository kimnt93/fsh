import type { LockedWhy } from "../src/screens/shell/Locked";

// How the page gets its key and where it keeps it. The link from the terminal holds a code that is
// good once: it leaves the address before anything is asked, also when that then fails, and is traded
// for the key. The key stays in this browser, in no address, no title, no message and no error.

export type Fetch = (path: string, init: RequestInit) => Promise<Response>;

const PLACE = "fsh-key";
const CODE = "#code=";
const TRADE_MS = 15_000;

/** What the door needs of a browser; a test gives it something else. */
export interface Browser {
  fetch: Fetch;
  storage: () => Storage;
  location: Pick<Location, "hash" | "pathname" | "search">;
  history: Pick<History, "state" | "replaceState">;
}

export class Door {
  private readonly web: Browser;
  private opening: Promise<void> = Promise.resolve();
  private linkRefused = false;
  /** For a browser that stores nothing: the page then works until it is closed. */
  private kept: string | null = null;

  constructor(web: Browser) {
    this.web = web;
  }

  /** Trades the code of the address, when it holds one. True: a new key may come. */
  enter(): boolean {
    const { location, history } = this.web;
    if (!location.hash.startsWith(CODE)) {
      return false;
    }
    const code = location.hash.slice(CODE.length);
    history.replaceState(history.state, "", `${location.pathname}${location.search}`);
    this.opening = this.trade(code);
    return true;
  }

  /** The key, once the trade is over. An older one still counts when the new link was refused. */
  async key(): Promise<string | null> {
    await this.opening;
    try {
      return this.web.storage().getItem(PLACE) ?? this.kept;
    } catch {
      return this.kept;
    }
  }

  /** Why the server has turned the page away. */
  why(): LockedWhy {
    return this.linkRefused ? "used-link" : "no-key";
  }

  private async trade(code: string): Promise<void> {
    this.linkRefused = false;
    try {
      const answer = await this.web.fetch("/api/open", { method: "POST", headers: { "X-Fsh-Code": code }, signal: AbortSignal.timeout(TRADE_MS), ...QUIET });
      if (!answer.ok) {
        this.linkRefused = answer.status === 403;
        return;
      }
      const { key } = (await answer.json()) as { key: string };
      this.kept = key;
      this.web.storage().setItem(PLACE, key);
    } catch {
      // No server, no answer, or no storage: the first question says what is wrong.
    }
  }
}

/** Another tab has stored a key. */
export const isKeyEvent = (event: StorageEvent) => event.key === PLACE && event.newValue !== null;

/** Of each request: nothing is kept, and nothing says more than it must. */
export const QUIET = { cache: "no-store", credentials: "omit", redirect: "error", referrerPolicy: "no-referrer" } as const satisfies RequestInit;
