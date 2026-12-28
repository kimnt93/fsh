import { at, expect, live, settled, terminal, test, watch, withKey, type Board } from "./live";

// The link, the key, and whoever else tries: another browser, a foreign page, a foreign name for this computer.

const key = () => window.localStorage.getItem("fsh-key");

test("the link opens the page once, in one browser", async ({ page, browser }) => {
  const board = await terminal("start", { who: "person" });
  const seen = await watch(page, at(board));
  const asked: string[] = [];
  page.on("request", (request) => asked.push(`${request.method()} ${request.url()}`));
  await page.goto(board.link);
  await settled(page);
  expect(page.url()).toBe(`${at(board)}/`);
  const own = await page.evaluate(key);
  expect(own).toBeTruthy();
  const code = board.link.split("#code=")[1] ?? "-";
  expect(asked.filter((one) => one.includes(code) || one.includes(own ?? "-"))).toEqual([]);
  expect(asked.filter((one) => one.startsWith("POST"))).toEqual([`POST ${at(board)}/api/open`]);
  expect(seen).toEqual({ elsewhere: [], said: [] });

  // The same browser again, and another tab of it.
  await page.reload();
  await settled(page);
  const tab = await page.context().newPage();
  await tab.goto(`${at(board)}/people`);
  await settled(tab);

  const other = await (await browser.newContext()).newPage();
  await other.goto(board.link);
  await expect(other.getByRole("heading", { level: 1, name: "This link was used already" })).toBeVisible();
  expect(other.url()).toBe(`${at(board)}/`);
  await other.goto(`${at(board)}/people`);
  await expect(other.getByRole("heading", { level: 1, name: "This page has no key" })).toBeVisible();

  // Enter in the terminal: the new link works in the page that is open there.
  const { link } = await terminal("link", { port: board.port });
  await other.goto(link);
  await settled(other);
  await other.context().close();
  await terminal("stop", { port: board.port });
});

test("who has no store yet hears how to make one", async ({ page }) => {
  const board = await terminal<Board>("key", { who: "new" });
  await withKey(page, board);
  await page.goto(`${at(board)}/search?q=breakout`);
  await expect(page.getByRole("alert")).toContainText("fsh kb init");
  await page.getByRole("link", { name: "Overview", exact: true }).click();
  await expect(page.getByRole("alert").first()).toContainText("fsh kb init");
  await terminal("stop", { port: board.port });
});

test("a page that stays open over a new start of the server", async ({ page }) => {
  const board = await terminal("start", { who: "person" });
  await page.goto(board.link);
  await settled(page);
  await terminal("stop", { port: board.port });
  await page.getByRole("link", { name: "People", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("The dashboard does not answer");
  await expect(page.getByRole("alert")).toContainText("fsh dashboard");

  const { link } = await terminal("start", { who: "person", port: board.port });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "This page has no key" })).toBeVisible();

  // Another tab opens the new link; this one hears of the key and goes on.
  const tab = await page.context().newPage();
  await tab.goto(link);
  await settled(tab);
  await expect(page.getByRole("table", { name: "People" })).toBeVisible();
  await terminal("stop", { port: board.port });
});

test("a foreign page gets nothing, and shows nothing of the dashboard", async ({ page }) => {
  const home = at(live.person);
  await page.goto(`${live.control}/foreign`);
  const got = await page.evaluate(
    async ({ home, secret }) => {
      const tried = async (path: string, init?: RequestInit) => fetch(`${home}${path}`, init).then(async (answer) => `${answer.type} ${answer.status} ${await answer.text()}`, () => "refused");
      const loads = (tag: "script" | "img" | "link") =>
        new Promise<string>((done) => {
          const one = document.createElement(tag);
          one.onload = () => done("loaded");
          one.onerror = () => done("refused");
          if (one instanceof HTMLLinkElement) {
            Object.assign(one, { rel: "stylesheet", href: `${home}/index.css` });
          } else {
            one.src = `${home}/fsh.js`;
          }
          document.head.append(one);
        });
      return [
        await tried("/api/stats"),
        await tried("/api/stats", { headers: { "X-Fsh-Key": secret } }),
        await tried("/api/stats", { mode: "no-cors" }),
        await tried("/api/open", { method: "POST", mode: "no-cors" }),
        await loads("script"),
        await loads("img"),
        await loads("link"),
      ];
    },
    { home, secret: live.person.key },
  );
  expect(got).toEqual(Array.from({ length: 7 }, () => "refused"));
  // Firefox never answers about the page that it shows instead of a stopped frame, so nothing within a second counts as nothing. The frame beside it is
  // the proof that a page in a frame would be found.
  await page.setContent(`<iframe src="${home}/"></iframe><iframe src="${live.control}/foreign"></iframe>`);
  const inside = (n: number, what: string) =>
    Promise.race([
      page.frameLocator(`iframe >> nth=${n}`).locator(what).count().catch(() => 0),
      page.waitForTimeout(1000).then(() => 0),
    ]);
  await expect.poll(() => inside(1, "p")).toBe(1);
  expect(await inside(0, "#root")).toBe(0);
});

test("a foreign name that leads to this computer gets no page and no word", async ({ page }) => {
  for (const path of ["/", "/api/stats", "/fsh.js"]) {
    const answer = await page.goto(`http://evil.test:${live.person.port}${path}`);
    expect(answer?.status()).toBe(421);
    expect(await answer?.text()).not.toContain("root");
  }
});

test("a link to a source leaves no trace of the page", async ({ page }) => {
  await page.addInitScript((own) => window.localStorage.setItem("fsh-key", own), live.person.key);
  await page.goto(`${at(live.person)}/people/${live.rows.person}`);
  const link = page.getByRole("link", { name: /ada\.example/ });
  await expect(link).toHaveAttribute("rel", "noreferrer noopener");
  await expect(link).toHaveAttribute("target", "_blank");
});
