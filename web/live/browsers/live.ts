import { expect, test as base, type Page } from "@playwright/test";

// What the tests share: the dashboards that run, and a page that writes down what must not happen in it.

export interface Board {
  port: number;
  link: string;
  key: string;
  /** Of a dashboard with a store of its own. */
  rows?: Rows | null;
}
interface Rows {
  card: number;
  suspended: number;
  contradictions: number[];
  /** Cards that wait for the owner: one with everything, and one with nothing that may be missing. */
  samples: number[];
  question: number;
  person: string;
  bare: string;
  read: string;
}
interface Told {
  control: string;
  person: Board[];
  agent: Board[];
  rows: Rows;
  hidden: string;
  ran: string;
}

const told = JSON.parse(process.env["LIVE"] ?? "null") as Told;
/** Two tests at once share a dashboard at most: it has 32 places, and a browser takes six and gives them back a moment after its end. */
const own = <T,>(boards: T[]) => boards[Number(process.env["TEST_PARALLEL_INDEX"] ?? 0) % boards.length] as T;
export const live = { ...told, person: own(told.person), agent: own(told.agent) };
export const at = ({ port }: { port: number }) => `http://127.0.0.1:${port}`;

/** Does something in the terminal of a dashboard: `start`, `key`, `link`, `stop`; `paste`s a line into another one; `read_list` reads answers as the command does. */
export async function terminal<T = { port: number; link: string }>(what: string, values: Record<string, string | number> = {}): Promise<T> {
  const answer = await fetch(`${live.control}/${what}?${new URLSearchParams(Object.entries(values).map(([name, value]) => [name, String(value)]))}`);
  expect(answer.status).toBe(200);
  return (await answer.json()) as T;
}

export interface Watched {
  /** Requests to another place than this address. */
  elsewhere: string[];
  /** What the policy has stopped, errors of the page, and lines in the console; not the browser's own line about a 404 of `/api`, which is an answer. */
  said: string[];
}

export async function watch(page: Page, home: string): Promise<Watched> {
  const seen: Watched = { elsewhere: [], said: [] };
  page.on("request", (request) => {
    if (!request.url().startsWith(`${home}/`)) {
      seen.elsewhere.push(request.url());
    }
  });
  page.on("console", (message) => {
    if (!(message.text().includes("status of 404") && message.location().url.startsWith(`${home}/api/`))) {
      seen.said.push(message.text());
    }
  });
  page.on("pageerror", (error) => seen.said.push(String(error)));
  await page.exposeFunction("stoppedByThePolicy", (what: string) => seen.said.push(`the policy stopped ${what}`));
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (event) => {
      (window as unknown as { stoppedByThePolicy: (what: string) => void }).stoppedByThePolicy(`${event.violatedDirective} ${event.blockedURI} ${event.sample}`);
    });
  });
  return seen;
}

/** The page as a browser has it that opened the link before. */
export async function withKey(page: Page, board: Board): Promise<void> {
  await page.addInitScript((key) => window.localStorage.setItem("fsh-key", key), board.key);
}

/** Everything that was asked has its answer, and none of it failed. */
export async function settled(page: Page): Promise<void> {
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0);
  await expect(page.getByRole("alert")).toHaveCount(0);
}

export const test = base;
export { expect };
