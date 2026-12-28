import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

// The clickable prototype works at every width: the flows of the brief, on the mock scenarios.
// The page clock starts at design.json's "now"; runFor() moves the timers of the mock API.

const design = JSON.parse(readFileSync("design.json", "utf8")) as {
  now: string;
  screens: Record<string, { states: Record<string, string> }>;
};

test.beforeEach(async ({ page }, info) => {
  test.skip(info.project.name.endsWith("-dark"), "the flows do not depend on the colors");
  await page.clock.install({ time: new Date(design.now) });
});

const title = (page: Page) => page.getByRole("heading", { level: 1 });
const search = (page: Page) => page.getByRole("searchbox", { name: "Search the store" });

test("from the overview to a search, a card, a person and back", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("searchbox", { name: "What do you want to know?" }).fill("sell a breakout");
  await page.keyboard.press("Enter");
  await expect(search(page)).toHaveValue("sell a breakout");

  const hits = page.getByRole("list", { name: "Answers" });
  await hits.getByRole("link", { name: /^Sell part of a breakout early/ }).click();
  await expect(title(page)).toHaveText(/^Sell part of a breakout early/);
  await expect(page.getByRole("heading", { name: "Support", exact: true })).toBeVisible();
  const quotes = page.getByRole("list", { name: "Quotes" });
  await expect(quotes.getByRole("listitem").first()).toContainText("“");

  await quotes.getByRole("link", { name: "Marit Solvang-Reyes" }).first().click();
  await expect(title(page)).toHaveText("Marit Solvang-Reyes");
  await expect(page.getByRole("table", { name: "Accounts and pages" })).toBeVisible();

  await page.goBack();
  await page.getByRole("main").getByRole("link", { name: "Search", exact: true }).click();
  await expect(search(page)).toHaveValue("sell a breakout");
});

test("answers come while the words are typed", async ({ page }) => {
  await page.goto("/search");
  await search(page).pressSequentially("volume");
  await expect(page.getByRole("heading", { level: 2, name: /answers$/ })).toBeVisible();
  await expect(page.locator("mark").first()).toHaveText(/^volume/i);
  await search(page).fill("coffee harvest");
  await expect(page.getByText("Nothing in the store answers “coffee harvest”")).toBeVisible();
  await expect(page.locator("code")).toHaveText("fsh gap add --verdict no_answer --query 'coffee harvest'");
});

test("judge a proposal, take it back, and judge one that the agent sees another way", async ({ page }) => {
  await page.goto("/review");
  const question = page.getByRole("heading", { level: 2 }).first();
  await expect(question).toContainText("I. Verhoorn");
  await expect(page.getByText("The agent proposes")).toBeHidden();
  await page.clock.runFor(34_000);
  await page.getByRole("button", { name: "Yes, the same person" }).click();
  await expect(page.getByText("Waits for your terminal: “I. Verhoorn”: it is Ilse Verhoorn")).toBeVisible();
  await expect(page.locator("code")).toHaveText(/^fsh persons review --answers '112\.[0-9a-f]{12}=same:ilse-verhoorn\/3\d'$/);
  await expect(question).toContainText("Harkwell & Dray");
  await expect(question).toBeFocused();

  await page.getByRole("button", { name: "Take it back" }).click();
  await expect(question).toContainText("I. Verhoorn");
  await expect(page.getByText("The agent proposes")).toBeVisible(); // the first answer has told what it is
  await page.getByRole("button", { name: "Later" }).click();

  await page.getByRole("button", { name: "Yes, the same person" }).click();
  await expect(page.getByRole("heading", { name: "The agent sees it another way" })).toBeFocused();
  await expect(page.getByText("It is the account of the firm, not of the person.")).toBeVisible();
  await page.getByRole("button", { name: "Take the agent’s answer" }).click();
  await expect(page.getByText("Waits for your terminal: “Harkwell & Dray”: not a person, but a firm or a channel")).toBeVisible();
  await page.getByRole("button", { name: "Not a person" }).click();
  await page.getByRole("button", { name: "Keep my answer" }).click();
  await expect(page.getByRole("list", { name: "Answers for your terminal" }).getByRole("listitem")).toHaveCount(2);

  await page.getByRole("button", { name: "Settled" }).click();
  await expect(page.getByRole("list", { name: "Your answers" }).getByRole("listitem")).toHaveCount(1);
  await page.getByRole("list", { name: "Your answers" }).getByRole("button", { name: /^Take it back/ }).click();
  await expect(page.getByText("fsh review decide 97 --as reopen --reason='taken back on the page Review'", { exact: true })).toBeVisible();
});

test("explain a contradiction only with both cases and a reason", async ({ page }) => {
  await page.goto("/review/contradictions");
  const save = page.getByRole("button", { name: "Save the answer" });
  await expect(save).toBeDisabled();
  const cases = page.getByRole("textbox", { name: "This one is right when" });
  await cases.nth(0).fill("the stock is far above its average");
  await cases.nth(1).fill("it has just left its base");
  await page.getByRole("textbox", { name: "Your reason" }).fill("They don't speak of one moment.");
  await save.click();
  await expect(page.getByText("Waits for your terminal: both cards are right, each in its own case")).toBeVisible();
  await expect(page.locator("code")).toHaveText(
    "fsh review decide 7 --type contradiction --as explained --reason='They don'\\''t speak of one moment.' --when-a='the stock is far above its average' --when-b='it has just left its base'",
  );
});

test("an answer that is not saved says why and stays", async ({ page }) => {
  await page.goto("/review?scenario=save-fails");
  await page.getByRole("button", { name: "Yes, the same person" }).click();
  await expect(page.getByRole("alert")).toContainText("You have already settled this question in a terminal.");
  await expect(page.getByRole("heading", { level: 2 }).first()).toContainText("I. Verhoorn");
});

test("the graph works with the keyboard", async ({ page }) => {
  await page.goto("/graph/card:40");
  const middle = page.locator('[data-node="card:40"]');
  await middle.focus();
  await page.keyboard.press("ArrowRight");
  await expect(middle).not.toBeFocused();
  const now = page.locator("[data-node]:focus");
  await expect(now).toHaveAttribute("aria-pressed", "true");
  const name = ((await now.getAttribute("aria-label")) ?? "").replace(/, [^,]*(, support \d+)?$/, "");
  await expect(page.getByRole("heading", { level: 2, name })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(title(page)).toHaveText(name);
});

test("the graph opens at one step, and two steps are one choice away", async ({ page }) => {
  await page.goto("/graph/card:40");
  await expect(page.getByLabel("How far")).toHaveValue("1");
  const nodes = page.locator("[data-node]");
  await expect(nodes.first()).toBeVisible();
  const near = await nodes.count();
  await page.getByLabel("How far").selectOption("2");
  await expect.poll(() => nodes.count()).toBeGreaterThan(near);
});

test("the overview and the sources say the same about a site that no longer works", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Reading substack no longer works")).toBeVisible();
  await page.goto("/sources");
  const row = page.getByRole("table", { name: "Sites that you must allow" }).getByRole("row", { name: /^substack/ });
  await expect(row).toContainText("No longer works");
  await expect(row).toContainText("Two reads in a row found no author and no date");
});

test("500 nodes of more than 5,000 are there as a picture and as a list", async ({ page }) => {
  await page.goto("/graph/term:breakout?scenario=large");
  await expect(page.getByText("91 nodes")).toBeVisible();
  await page.getByLabel("How far").selectOption("2");
  await expect(page.getByText("500 of more than 5,000 nodes")).toBeVisible();
  await expect(page.locator("[data-node]")).toHaveCount(500);
  await page.getByRole("button", { name: "List" }).click();
  await expect(page.getByRole("table", { name: "Nodes of the graph" }).getByRole("row")).toHaveCount(101);
});

test("a failed load recovers on retry", async ({ page }) => {
  for (const path of ["/", "/card/40", "/sources", "/review", "/improvement"]) {
    await page.goto(`${path}?scenario=error`);
    await expect(page.getByRole("alert")).toContainText("What helps: close the other program");
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(page.getByRole("alert")).toBeHidden();
    await expect(page.getByRole("heading", { level: 2 }).first()).toBeVisible();
  }
});

test("a slow load says so after 3 seconds", async ({ page }) => {
  await page.goto("/card/40?scenario=slow");
  await expect(page.getByRole("status", { name: "The card is loading" })).toBeVisible();
  await expect(page.getByText("Still working")).toBeHidden();
  await page.clock.runFor(3_000);
  await expect(page.getByText("Still working")).toBeVisible();
});

test("without the helper process every answer is there, and the frame says why it is slower", async ({ page }) => {
  await page.goto("/search?q=breakout&scenario=helper-off");
  await expect(page.getByText("The helper process is not running")).toBeVisible();
  await page.clock.runFor(2_000);
  await expect(page.getByRole("list", { name: "Answers" })).toBeVisible();
});

test("no screen has a button that allows a site, logs in or forgets a person", async ({ page }) => {
  for (const [path, command] of [
    ["/sources", "fsh site resume x"],
    ["/sources", "fsh site import linkedin cookies.txt"],
    ["/people/ilse-verhoorn", "fsh forget person:ilse-verhoorn"],
  ] as const) {
    await page.goto(path);
    await expect(page.getByText(command, { exact: true })).toHaveCount(1);
    const names = await page.getByRole("button").evaluateAll((buttons) => buttons.map((button) => button.getAttribute("aria-label") ?? button.textContent));
    expect(names.filter((name) => /log ?in|forget|delete|turn on|resume|import/i.test(name ?? "") && !/^Copy the command/.test(name ?? ""))).toEqual([]);
  }
});

test("the gallery shows every state", async ({ page }) => {
  const drawn = Object.values(design.screens)
    .flatMap(({ states }) => Object.values(states))
    .filter((description) => !description.startsWith("none:"));
  await page.goto("/gallery");
  await expect(page.locator("iframe")).toHaveCount(drawn.length);
});
