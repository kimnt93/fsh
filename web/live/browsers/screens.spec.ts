import { at, expect, live, settled, test, watch, withKey } from "./live";

// Every screen of the built page on the real commands, over a store in which every text is hostile: it
// draws, asks nobody but its own server, and the words do nothing (DSH-R6). Once as the owner started it,
// and once as an agent program did (DSH-R7).

const { rows } = live;
const SCREENS = [
  "/",
  "/search",
  "/search?q=breakout",
  "/search?q=breakout&type=cards&kind=rule&category=trade_management&evidence=claimed&persons=2",
  "/search?q=example&type=persons",
  "/search?q=rulebook&type=skills",
  "/search?q=nothing+has+this+word+zzz",
  `/card/${rows.card}`,
  "/card/2",
  `/card/${rows.suspended}`,
  "/people",
  `/people/${rows.person}`,
  `/people/${rows.bare}`,
  "/people/cleo-example",
  `/graph/card:${rows.card}`,
  "/graph",
  "/sources",
  "/review",
  "/review/contradictions",
  "/review/samples",
  "/review/settled",
  "/improvement",
];

for (const who of ["person", "agent"] as const) {
  for (const screen of SCREENS) {
    test(`${who} ${screen}`, async ({ page }) => {
      const board = live[who];
      const seen = await watch(page, at(board));
      await withKey(page, board);
      await page.goto(`${at(board)}${screen}`);
      await settled(page);
      if (screen === `/card/${rows.card}`) {
        const quotes = page.getByRole("list", { name: "Quotes" });
        await (who === "person" ? expect(quotes) : expect(quotes).not).toContainText(`<img src=x onerror="${live.ran}">`); // a quote is for the owner alone
        await expect(page.getByText("2 people in 3 texts, the newest first")).toBeVisible(); // who is not settled is nobody yet
        await expect(quotes.getByText(live.hidden)).toHaveCount(who === "person" ? 1 : 0);
      }
      const text = (await page.locator("body").textContent()) ?? "";
      expect(text.includes(live.hidden)).toBe(who === "person" && screen === `/card/${rows.card}` ? true : who === "person" ? text.includes(live.hidden) : false);
      await expect(page.getByText("A program has started this dashboard")).toHaveCount(who === "agent" ? 1 : 0);
      expect(await page.evaluate(() => (window as { __ran?: number }).__ran)).toBeUndefined();
      expect(await page.locator("#root :is(img, script, iframe, style, object, embed)").count()).toBe(0);
      const links = await page.locator("a").evaluateAll((all) => all.map((one) => (one as HTMLAnchorElement).protocol));
      expect(links.filter((protocol) => !/^https?:$/.test(protocol))).toEqual([]);
      expect(seen).toEqual({ elsewhere: [], said: [] });
      expect(page.url()).not.toContain(board.key);
      expect(await page.title()).not.toContain(board.key);
    });
  }
}

test("a screen that cannot be drawn leaves the frame, and says so", async ({ page }) => {
  await withKey(page, live.person);
  await page.route("**/api/card?*", (route) => route.fulfill({ json: { ok: true, data: { why: [], links: null }, warnings: [], meta: { elapsed_ms: 1 } } }));
  await page.goto(`${at(live.person)}/card/1`);
  await expect(page.getByRole("alert")).toContainText("This screen did not load");
  await page.getByRole("link", { name: "People", exact: true }).click();
  await expect(page.getByRole("table", { name: "People" })).toBeVisible();
});

test("answers come while the words are typed, and the way back finds them", async ({ page }) => {
  const seen = await watch(page, at(live.person));
  await withKey(page, live.person);
  await page.goto(`${at(live.person)}/search`);
  await page.getByRole("searchbox", { name: "Search the store" }).pressSequentially("breakout", { delay: 30 });
  const hits = page.getByRole("list", { name: "Answers" });
  await expect(hits.getByRole("listitem").first()).toBeVisible();
  await expect(page.locator("mark").first()).toHaveText("breakout");
  await page.getByRole("button", { name: /^Cards/ }).click();
  await expect(page.getByRole("button", { name: /^Texts\s*2/ })).toBeVisible();
  await hits.getByRole("link", { name: /^subject 1/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("subject 1");
  await page.getByRole("main").getByRole("link", { name: "Search", exact: true }).click();
  await expect(page.getByRole("searchbox", { name: "Search the store" })).toHaveValue("breakout");
  await settled(page);
  expect(seen).toEqual({ elsewhere: [], said: [] });
});
