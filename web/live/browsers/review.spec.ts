import type { PersonDecision, SampleDecision } from "../../src/contract/fsh";
import { answersCommand, answerWord, cardsCommand, cardWord } from "../../src/screens/review/commands";
import { at, expect, live, settled, terminal, test, watch, withKey, type Board } from "./live";

// The whole way of an answer: given in the page, its command pasted into a terminal, the word typed there, and
// then gone from the list and among the settled ones. On a store of its own, because this test changes it.

const paste = (board: Board, line: string, word: string) => terminal<{ exit: number; text: string }>("paste", { port: board.port, line, word });

test("answered in the page, stored in a terminal, gone from the list, taken back", async ({ page }) => {
  test.setTimeout(120_000);
  const board = await terminal<Board>("key", { who: "own" });
  const rows = board.rows ?? live.rows;
  const seen = await watch(page, at(board));
  await withKey(page, board);
  await page.addInitScript(() => {
    // What Copy hands over, also in a browser that lets no test read the clipboard.
    Object.defineProperty(navigator, "clipboard", { value: { writeText: (text: string) => ((document.title = `copied ${text}`), Promise.resolve()) } });
  });
  const back = () => page.evaluate(() => window.dispatchEvent(new Event("focus")));
  const copied = async () => {
    await page.getByRole("button", { name: /^Copy the command fsh (persons|review)/ }).click();
    const title = await page.title();
    expect(title).toMatch(/^copied fsh /);
    return title.slice("copied ".length);
  };
  const waits = page.getByText("Waits for your terminal: ");
  const count = page.getByRole("button", { name: /^People/ });
  const decided = page.getByRole("list", { name: "Your answers" }).getByRole("listitem");

  // One question by its address: the agent has proposed the same person, and the page says nothing of it.
  await page.goto(`${at(board)}/review/people/${rows.question}`);
  await settled(page);
  await expect(count).toHaveText("People4");
  await expect(page.getByText("the same firm")).toHaveCount(0);
  await expect(page.getByText("An agent has a proposal.")).toBeVisible();
  await page.getByRole("button", { name: "Yes, the same person" }).click();
  await expect(waits).toBeVisible();
  await expect(count).toHaveText("People3");
  await page.reload();
  await expect(waits).toBeVisible(); // it outlives a reload
  await expect(count).toHaveText("People3");
  const line = await copied();
  expect(line).toMatch(new RegExp(`^fsh persons review --answers '${rows.question}\\.[0-9a-f]{12}=same:${rows.person}/\\d+'$`));

  // Another word stores nothing, and the page still knows the answer.
  expect((await paste(board, line, "yes")).exit).not.toBe(0);
  await back();
  await expect(waits).toBeVisible();
  const stored = await paste(board, line, "people");
  expect(stored.text).toContain('"answered":1');
  expect(stored.exit).toBe(0);
  await back();
  await expect(waits).toHaveCount(0);
  await expect(count).toHaveText("People3");
  await expect(page.getByRole("button", { name: "All right" })).toHaveCount(0);
  await page.getByRole("button", { name: "Settled" }).click();
  await expect(decided).toHaveCount(3);
  await expect(decided.first()).toContainText("“Ada Example”: It is Ada Example");

  // Taken back: the command opens the question again.
  await decided.first().getByRole("button", { name: /^Take it back/ }).click();
  const reopen = await copied();
  expect(reopen).toBe(`fsh review decide ${rows.question} --as reopen --reason='taken back on the page Review'`);
  expect((await paste(board, reopen, String(rows.question))).exit).toBe(0);
  await back();
  await expect(decided).toHaveCount(2);
  await expect(count).toHaveText("People3"); // it waits for an agent first
  await page.getByRole("button", { name: /^People/ }).click();

  // A question answered here and, another way, in the terminal: what was typed there counts.
  await page.getByRole("button", { name: "No, somebody new" }).click();
  await page.getByRole("button", { name: "Keep my answer" }).or(waits).first().click();
  await expect(waits).toBeVisible();
  const [, number = ""] = /'(\d+)\./.exec(await copied()) ?? [];
  expect((await paste(board, `fsh review decide ${number} --as no-person --reason 'a firm'`, number)).exit).toBe(0);
  await back();
  await expect(waits).toHaveCount(0);
  await expect(page.getByRole("button", { name: "All right" })).toHaveCount(0);
  await page.getByRole("button", { name: "Settled" }).click();
  await expect(decided.first()).toContainText("Not a person, but a firm or a channel");

  // Two cards that say the opposite, in the owner's own words.
  await page.getByRole("button", { name: /^Contradictions/ }).click();
  await page.getByRole("textbox", { name: "This one is right when" }).nth(0).fill("it's far above \\ its average");
  await page.getByRole("textbox", { name: "This one is right when" }).nth(1).fill("$(touch ran)\nand `touch ran`");
  await page.getByRole("textbox", { name: "Your reason" }).fill("-- two moments, isn't it?");
  await page.getByRole("button", { name: "Save the answer" }).click();
  await expect(waits).toBeVisible();
  const [open = 0] = rows.contradictions;
  const answer = await paste(board, await copied(), String(open));
  expect(answer.exit, answer.text).toBe(0);
  await back();
  await expect(waits).toHaveCount(0);
  await page.goto(`${at(board)}/card/2`);
  await settled(page);
  await expect(page.getByText("$(touch ran) and `touch ran`").first()).toBeVisible();

  // A card of the sample: judged as wrong in the page, stored in the terminal, and counted under Improvement.
  await page.goto(`${at(board)}/improvement`);
  await settled(page);
  await expect(page.getByText("1 of the last 1 cards that you checked were right.")).toBeVisible();
  await page.goto(`${at(board)}/review/samples`);
  await settled(page);
  const cards = page.getByRole("button", { name: /^Cards to check/ });
  await expect(cards).toHaveText("Cards to check2");
  await expect(page.getByRole("link", { name: /^sample 7000001/ })).toBeVisible();
  await page.getByRole("button", { name: "Wrong", exact: true }).click();
  await page.getByRole("button", { name: "The quote does not say it" }).click();
  await expect(waits).toBeVisible();
  await expect(cards).toHaveText("Cards to check1");
  const judged = await copied();
  expect(judged).toMatch(new RegExp(`^fsh review decide --type sample --answers '${rows.samples[0]}\\.[0-9a-f]{12}=wrong:quote/\\d+'$`));
  expect((await paste(board, judged, "yes")).exit).not.toBe(0);
  await back();
  await expect(waits).toBeVisible();
  const kept = await paste(board, judged, "cards");
  expect(kept.exit, kept.text).toBe(0);
  await back();
  await expect(waits).toHaveCount(0);
  await expect(cards).toHaveText("Cards to check1");
  await expect(page.getByRole("link", { name: /^sample 7000002/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "All right" })).toHaveCount(0);
  await page.goto(`${at(board)}/improvement`);
  await settled(page);
  await expect(page.getByText("1 of the last 2 cards that you checked were right.")).toBeVisible();
  expect(seen).toEqual({ elsewhere: [], said: [] });
  await terminal("stop", { port: board.port });
});

test("below a program nobody answers, also in a browser that holds a list", async ({ page }) => {
  await withKey(page, live.agent);
  await page.goto(`${at(live.agent)}/review`);
  await settled(page);
  await expect(page.getByText("Only you answer these questions")).toBeVisible();
  for (const tab of [/^People/, /^Contradictions/, "Settled"]) {
    await page.getByRole("button", { name: tab }).click();
    await settled(page);
    const names = await page.getByRole("main").getByRole("button").evaluateAll((all) => all.map((one) => one.textContent ?? ""));
    expect(names.filter((name) => !/^(People|Contradictions|Cards to check|Settled|Copy)/.test(name))).toEqual([]);
    await expect(page.getByRole("textbox")).toHaveCount(0);
  }
});

test("the terminal reads each list that the page writes, and refuses what the page does not write", async ({ browserName }) => {
  test.skip(browserName !== "chromium", "no browser is in it");
  const some = <T,>(all: readonly T[]) => all[Math.floor(Math.random() * all.length)] as T;
  const word = (letters: string, most: number) => Array.from({ length: 1 + Math.floor(Math.random() * most) }, () => some([...letters])).join("");
  const given = (id: number): PersonDecision => {
    const as = some(["same", "not-same", "new", "no-person"] as const);
    const person = as === "same" || as === "not-same" ? some([`${word("abz09", 8)}-${word("abz09", 5)}`, word("abz09", 9), "-a", "a--b", "", "a b", "A", "a/1", "é"]) : null;
    return { type: "person", id, mark: some([word("0123456789abcdef", 1).repeat(12), "abc", "0123456789AB"]), as, person, seconds: some([null, 0, 7, 42, 299, 300, 301, -1, 1.5]) };
  };
  const read = async (text: string) => terminal<{ answers?: PersonDecision[]; code?: string }>("read_list", { text });
  for (let round = 0; round < 60; round += 1) {
    const all = Array.from({ length: 20 }, (_, index) => given(1 + index + 20 * Math.floor(Math.random() * 1e12)));
    const good = all.filter((one) => answerWord(one) !== null);
    if (good.length > 0) {
      const text = /'(.*)'$/.exec(answersCommand(good))?.[1] ?? "";
      expect((await read(text)).answers).toEqual(good);
    }
  }
  const judged = (id: number): SampleDecision => {
    const as = some(["right", "wrong", "unclear"] as const);
    const cause = some(["quote", "condition", "person", "worthless", ...(as === "wrong" ? [] : [null, null, null, null])] as const);
    return { type: "sample", id, mark: some([word("0123456789abcdef", 1).repeat(12), word("0123456789abcdef", 1).repeat(12), "abc", "0123456789AB"]), as, cause, seconds: some([null, 0, 7, 42, 299, 300, 301, -1, 1.5]) };
  };
  for (let round = 0; round < 30; round += 1) {
    const good = Array.from({ length: 20 }, (_, index) => judged(1 + index + 20 * Math.floor(Math.random() * 1e12))).filter((one) => cardWord(one) !== null);
    if (good.length > 0) {
      const text = /'(.*)'$/.exec(cardsCommand(good))?.[1] ?? "";
      expect((await terminal<{ answers?: SampleDecision[] }>("read_list", { text, about: "sample" })).answers).toEqual(good);
    }
  }
  for (const text of ["", " ", "12.0123456789ab=owner", "12.0123456789ab=new/007", "012.0123456789ab=new"]) {
    expect((await read(text)).code).toBe("VALIDATION_ERROR");
  }
});

test("the graph with the mouse and with the keys, and as a list", async ({ page }) => {
  const seen = await watch(page, at(live.person));
  await withKey(page, live.person);
  await page.goto(`${at(live.person)}/graph/person:${live.rows.person}`);
  await settled(page);
  const middle = page.locator(`[data-node="person:${live.rows.person}"]`);
  const card = page.locator('[data-node="card:1"]');
  await card.click();
  await expect(card).toHaveAttribute("aria-pressed", "true");
  await middle.focus();
  await page.keyboard.press("ArrowRight");
  const now = page.locator("[data-node]:focus");
  await expect(now).toHaveAttribute("aria-pressed", "true");
  expect(await now.getAttribute("data-node")).not.toBe(`person:${live.rows.person}`);
  await expect(page.locator('[data-node^="source:"]')).toHaveCount(0);
  const near = await page.locator("[data-node]").count();
  await page.getByLabel("How far").selectOption("2");
  await expect.poll(() => page.locator("[data-node]").count()).toBeGreaterThan(near);
  await page.getByRole("button", { name: "List" }).click();
  await expect(page.getByRole("table", { name: "Nodes of the graph" })).toContainText("subject 1");
  expect(seen).toEqual({ elsewhere: [], said: [] });
});

test("the sources say how each login is, and what to type about it", async ({ page }) => {
  await withKey(page, live.person);
  await page.goto(`${at(live.person)}/sources`);
  await settled(page);
  const row = (site: string) => page.getByRole("table", { name: "Sites that you must allow" }).getByRole("row", { name: new RegExp(`^${site}`) });
  await expect(row("imported.example")).toContainText("Until ");
  await expect(row("imported.example")).toContainText("fsh site off imported.example");
  await expect(row("ended.example")).toContainText("Has ended");
  await expect(row("ended.example")).toContainText("fsh site import ended.example cookies.txt");
  await expect(row("stopped.example")).toContainText("It has shown a check.");
  await expect(row("stopped.example")).toContainText("fsh site resume stopped.example");
  await expect(page.getByRole("table", { name: "Sessions of the reading agent" })).toContainText("Reads invented");
  await expect(page.getByRole("heading", { name: /^Read next/ })).toBeVisible();
  await expect(page.getByText("2 in line")).toBeVisible();
});

test("the cards to check say nothing of what made them, and Improvement what is broken", async ({ page }) => {
  const answers: Promise<string>[] = [];
  page.on("response", (response) => {
    if (new URL(response.url()).pathname === "/api/samples") {
      answers.push(response.text());
    }
  });
  await withKey(page, live.person);
  await page.goto(`${at(live.person)}/review/samples`);
  await settled(page);
  await expect(page.getByRole("link", { name: /^sample 7000001/ })).toBeVisible();
  await page.getByRole("button", { name: "Later" }).click();
  await expect(page.getByText("Unknown voice")).toBeVisible();
  await expect(page.getByText("A text without a title")).toBeVisible();
  expect(answers.length).toBeGreaterThan(0);
  // Neither the version nor that a session has judged one of them already.
  expect((await Promise.all(answers)).filter((text) => /aaaaaaaaaaa|"(version|by|answer|cause|drawn_at)"/.test(text))).toEqual([]);
  await page.goto(`${at(live.person)}/improvement`);
  await settled(page);
  await expect(page.getByRole("main")).toContainText("2 of 9 posts are complete");
  await expect(page.getByRole("main")).toContainText("20 texts without a card");
});
