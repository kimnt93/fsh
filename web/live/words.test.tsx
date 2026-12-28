import { act, cleanup, render } from "@testing-library/react";
import { Dashboard } from "../src/app/Dashboard";
import type { Answer, FshApi } from "../src/contract/fsh";
import { readyWorld } from "../src/mocks/sets";
import { createStore } from "../src/mocks/store";
import { parse } from "./clean";
import { answers, mapTexts } from "./types";

// DSH-R6 on the real screens: every free text of every answer holds what a stranger could write to do
// something in the page. The two browsers see the same on the real commands: `make live`.

const RAN = "window.__ran = 1";
const HARM = ` <img src=x onerror="${RAN}"><script>${RAN}</script><svg onload="${RAN}"></svg><a href="javascript:${RAN}">x</a><style>*{display:none}</style> \${${RAN}} \u202ednuora\u2066 \u001b[31m </span><!--`;
/** Marks that turn text around, and control characters other than tab and line end. */
const TURNS = /[\u202a-\u202e\u2066-\u2069]|(?![\t\r\n])\p{Cc}/u;
const shapes = answers("src/contract/fsh.ts");

/** Days and the names of rows stay, or a screen would not ask its next question; an address becomes one that runs a script. */
const harmful = (text: string) => {
  if (/^\d{4}-\d{2}/.test(text) || /^(card|person|term|content):/.test(text) || text === "ilse-verhoorn") {
    return text;
  }
  return /^https?:/.test(text) ? `javascript:${RAN}//${text}` : `${text}${HARM}`;
};

function hostile(): FshApi {
  const store = createStore(readyWorld()) as unknown as Record<string, (...args: unknown[]) => unknown>;
  const call = (name: string, ...args: unknown[]): Promise<Answer<unknown>> => {
    const shape = shapes[name];
    const data = store[name]?.(...args.filter((one) => !(one instanceof AbortSignal)));
    // Through the reader of the client, as every real answer.
    return shape ? Promise.resolve({ data: parse(JSON.stringify(mapTexts(shape, data, harmful))), warnings: [], meta: { elapsed_ms: 1 } }) : Promise.reject(new Error(name));
  };
  return new Proxy({}, { get: (_target, name) => (...args: unknown[]) => call(String(name), ...args) }) as FshApi;
}

const SCREENS: [string, string][] = [
  ["/", "Overview"],
  ["/search?q=breakout", "Search"],
  ["/card/40", "Card"],
  ["/card/46", "Card"],
  ["/people", "People"],
  ["/people/ilse-verhoorn", "People"],
  ["/people/marit-solvang-reyes", "People"],
  ["/graph/card:40", "Graph"],
  ["/sources", "Sources"],
  ["/review", "Review"],
  ["/review/contradictions", "Review"],
  ["/review/samples", "Review"],
  ["/review/settled", "Review"],
  ["/improvement", "Improvement"],
];

async function draw(address: string): Promise<HTMLElement> {
  const [path = "/", search = ""] = address.split("?");
  const { container } = render(
    <Dashboard api={hostile()} place={{ path, search: search && `?${search}`, visit: 0 }} theme="light" onTheme={() => undefined} today="2026-12-01" />,
  );
  // The search waits for a pause in the typing; every other screen asks at once.
  for (let turn = 0; turn < 200 && (turn < 3 || container.querySelector('[aria-busy="true"]')); turn += 1) {
    await act(() => new Promise((done) => setTimeout(done, 10)));
  }
  return container;
}

describe("DSH-R6", () => {
  afterEach(() => {
    cleanup();
    delete (window as { __ran?: number }).__ran;
  });

  it.each(SCREENS)("DSH-R6: words of the store do nothing at %s", async (address, screen) => {
    const drawn = await draw(address);
    const { textContent: text } = drawn;
    // The planted words are there, as letters; else this test would look at an empty screen.
    expect(text).toContain(`<img src=x onerror="${RAN}"><script>`);
    expect(text).not.toMatch(/did not load|is loading/);
    expect(drawn.querySelector('nav [aria-current="page"]')?.textContent).toContain(screen === "Card" ? "Search" : screen);
    expect(drawn.ownerDocument.querySelectorAll("img, script, iframe, object, embed, style:not([data-vite-dev-id]), svg[onload], [src], [srcset], [action], [style*='url(']")).toHaveLength(0);
    for (const one of drawn.querySelectorAll("*")) {
      expect(one.getAttributeNames().filter((name) => name.startsWith("on"))).toEqual([]);
    }
    for (const link of drawn.querySelectorAll("a")) {
      expect(link.getAttribute("href")).toMatch(/^(https?:\/\/|\/(?!\/)|#content$)/);
      if (link.target === "_blank") {
        expect(link.rel).toBe("noreferrer noopener");
      }
    }
    expect(text).not.toMatch(TURNS);
    expect(document.title).not.toMatch(TURNS);
    expect((window as { __ran?: number }).__ran).toBeUndefined();
  });

  it("DSH-R6: only http and https addresses become links", async () => {
    const drawn = await draw("/card/40");
    expect([...drawn.querySelectorAll('a[target="_blank"]')]).toEqual([]);
  });
});
