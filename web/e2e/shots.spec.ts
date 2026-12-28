import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";

// Every state of design.json at every width (one project per width): a full-page screenshot in
// shots/<width>/<screen>/<state>.png and what the page did in .design/shots/. This spec records;
// the handoff check (design_check.py) judges: horizontal overflow, axe violations, console errors.

interface Design {
  now: string;
  screens: Record<string, { states: Record<string, string> }>;
}

const design = JSON.parse(readFileSync("design.json", "utf8")) as Design;
const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22a", "wcag22aa"];

// The audit of 500 nodes takes half a minute on a busy computer.
test.describe.configure({ timeout: 120_000 });

for (const [screen, { states }] of Object.entries(design.screens)) {
  for (const [state, description] of Object.entries(states)) {
    if (description.startsWith("none:")) {
      continue;
    }
    test(`${screen} ${state}`, async ({ page }, info) => {
      const width = info.project.name;
      const errors: string[] = [];
      page.on("console", (message) => {
        if (message.type() === "error") {
          errors.push(message.text());
        }
      });
      page.on("pageerror", (error) => errors.push(error.message));
      await page.clock.setFixedTime(new Date(design.now));
      await page.goto(`/gallery/${screen}/${state}`);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.evaluate(() => document.fonts.ready);
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      const axe = await new AxeBuilder({ page }).withTags(WCAG).analyze();
      const file = `shots/${width}/${screen}/${state}.png`;
      await page.screenshot({ path: file, fullPage: true, animations: "disabled", caret: "hide" });
      mkdirSync(`.design/shots/${width}`, { recursive: true });
      const record = {
        width,
        screen,
        state,
        file,
        viewport: page.viewportSize(),
        overflow,
        errors,
        axe: axe.violations.map((violation) => ({
          id: violation.id,
          impact: violation.impact ?? null,
          help: violation.help,
          targets: violation.nodes.map((node) => node.target.join(" ")),
        })),
      };
      writeFileSync(
        `.design/shots/${width}/${screen}--${state}.json`,
        `${JSON.stringify(record, null, 2)}\n`,
      );
    });
  }
}
