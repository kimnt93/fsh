// @vitest-environment node
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { PersonDecision, SampleDecision } from "../src/contract/fsh";
import { flat, shellWord, word } from "../src/screens/format";
import { answersCommand, answerWord, cardsCommand, cardWord, contradictionCommand, reopenCommand } from "../src/screens/review/commands";

// What the page shows for a terminal, read by real shells, and in the form that the command takes. The same
// file of examples is read by tests/dashboard/test_page.py, which gives each one to the command itself.

const SHELLS = ["bash", "dash", "fish"].filter((shell) => spawnSync(shell, ["-c", "exit 0"]).status === 0);
/** What a command gets as its arguments when this line is typed. */
const typed = (shell: string, line: string) => {
  const { stdout, status } = spawnSync(shell, ["-c", `node -e 'process.stdout.write(JSON.stringify(process.argv.slice(1)))' -- ${line}`], { encoding: "utf8", env: { PATH: process.env["PATH"] ?? "", HOME: "/nonexistent" } });
  expect(status).toBe(0);
  return JSON.parse(stdout) as string[];
};

const TEXTS = [
  "They speak of two moments.",
  "it doesn't hold",
  "back\\slash",
  "ends in a backslash\\",
  "\\'; touch x; '\\",
  "$(touch x) `touch x` $HOME ${HOME}",
  'he said "no"',
  "a\nb\r\nc\td",
  "-rf --reason",
  "",
  "* ? [a-z] {a,b} ~ ! # & | ; < > ( ) % ^",
  "日本 שלום é 😀",
  "turned \u202ednuora\u2066 \u001b[31m\u0007\u0000 \u200b hidden",
];

describe("a text in a command", () => {
  it("is tried in a shell", () => expect(SHELLS).toContain("bash"));
  it.each(SHELLS)("%s reads all 13 as they were written, on one line and without what nobody sees", (shell) => {
    const line = TEXTS.map((text) => `--reason=${shellWord(text)}`).join(" ");
    expect(line).not.toMatch(/[\p{Cc}\p{Cf}]/u);
    expect(typed(shell, line)).toEqual(TEXTS.map((text) => `--reason=${text.replace(/[\p{Cc}\p{Cf}]+/gu, " ")}`));
  });
  it.each(SHELLS)("%s reads a name as it is, bare or in quotes", (shell) => {
    const bare = ["x", "forum.example", "forum-1.schifffahrtselektrizität.example", "日本.example", "card:7", "a_b"];
    const quoted = ["-rf", "", "a b", "~kim", "a;id", "$HOME", "a=b", "it's", "a\u3164b", "a\n"];
    expect(bare.map(word)).toEqual(bare);
    expect(quoted.map(word)).toEqual(quoted.map(shellWord));
    expect(typed(shell, bare.map(word).join(" "))).toEqual(bare);
  });
  it.each(SHELLS)("%s reads the commands of the page as the words that they are", (shell) => {
    for (const text of TEXTS) {
      const both = { type: "contradiction", id: 7, mark: "m", as: "explained", reason: flat(text), when_a: flat(text), when_b: "x" } as const;
      expect(typed(shell, contradictionCommand(both))).toEqual(["fsh", "review", "decide", "7", "--type", "contradiction", "--as", "explained", `--reason=${flat(text)}`, `--when-a=${flat(text)}`, "--when-b=x"]);
    }
    expect(typed(shell, contradictionCommand({ type: "contradiction", id: 7, mark: "m", as: "withdrawn", reason: "none" }))).toEqual(["fsh", "review", "decide", "7", "--type", "contradiction", "--as", "withdrawn", "--reason=none"]);
    expect(typed(shell, reopenCommand(12))).toEqual(["fsh", "review", "decide", "12", "--as", "reopen", "--reason=taken back on the page Review"]);
  });
});

interface Examples {
  lists: { answers: PersonDecision[]; text: string }[];
  refused: PersonDecision[];
  cards: { answers: SampleDecision[]; text: string }[];
  refused_cards: SampleDecision[];
}
const { lists, refused, cards, refused_cards: refusedCards } = JSON.parse(readFileSync(new URL("./answers.examples.json", import.meta.url), "utf8")) as Examples;

describe("the list of answers in one command", () => {
  it("is what the examples say", () => {
    expect(lists.length).toBeGreaterThan(5);
    for (const { answers, text } of lists) {
      expect(answersCommand(answers)).toBe(`fsh persons review --answers '${text}'`);
    }
  });
  it("has no word for an answer that the command does not take", () => {
    expect(refused.length).toBeGreaterThan(5);
    expect(refused.map(answerWord)).toEqual(refused.map(() => null));
    const one = { type: "person", id: 12, mark: "31af580e307d", as: "same", person: "ada", seconds: null } as const;
    expect([{ ...one, person: "ada/1" }, { ...one, as: "new" as const }, { ...one, person: "ada\n" }].map(answerWord)).toEqual([null, null, null]); // read as another answer
  });
  it.each(SHELLS)("%s hands it over in one piece", (shell) => {
    for (const { answers, text } of lists) {
      expect(typed(shell, answersCommand(answers))).toEqual(["fsh", "persons", "review", "--answers", text]);
    }
  });
});

describe("the list of judged cards in one command", () => {
  it("is what the examples say, and has no word for an answer that the command does not take", () => {
    expect(cards.length).toBeGreaterThan(3);
    for (const { answers, text } of cards) {
      expect(cardsCommand(answers)).toBe(`fsh review decide --type sample --answers '${text}'`);
    }
    expect(refusedCards.length).toBeGreaterThan(5);
    expect(refusedCards.map(cardWord)).toEqual(refusedCards.map(() => null));
  });
  it.each(SHELLS)("%s hands it over in one piece", (shell) => {
    for (const { answers, text } of cards) {
      expect(typed(shell, cardsCommand(answers))).toEqual(["fsh", "review", "decide", "--type", "sample", "--answers", text]);
    }
  });
});
