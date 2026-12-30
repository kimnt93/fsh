import { render, screen } from "@testing-library/react";
import type { ImproveStatus, NextSample, ReviewQueue } from "../contract/fsh";
import { emptyWorld, readyWorld } from "../mocks/sets";
import { createStore } from "../mocks/store";
import { ImprovementView } from "./improvement/ImprovementView";
import { reviewReducer, startReview, type ReviewState } from "./review/state";
import type { Load } from "./load";
import { ReviewView } from "./review/ReviewView";

// What the two screens say of the cards that are judged, where no picture shows it.

const loaded = <T,>(data: T): Load<T> => ({ status: "ready", data });
const nothing = () => undefined;
const drawnReview = (state: ReviewState) => render(<ReviewView load={loaded(state)} onRetry={nothing} dispatch={nothing} onTab={nothing} />);
const improvement = (status: ImproveStatus) => render(<ImprovementView load={loaded(status)} onRetry={nothing} />);
const [ready, empty] = [createStore(readyWorld()), createStore(emptyWorld())];

describe("the cards to check", () => {
  it.each<[NextSample | null, string]>([
    [{ cards_missing: 40, day: "2026-12-08" }, "The next cards are drawn at random after 40 more new cards, or on 8 Dec 2026."],
    [{ cards_missing: 1, day: null }, "The next cards are drawn at random after 1 more new card."],
    [{ cards_missing: 0, day: "2026-12-08" }, "The next cards are drawn at random when an agent works next."],
    [null, "No cards are drawn while no version of the instructions for cards is in use."],
  ])("say when the next ones are drawn while none waits: %j", (next, text) => {
    drawnReview(startReview({ ...empty.reviews(), next_sample: next }, "samples"));
    expect(screen.getByText(text)).toBeVisible();
  });
  it("wait in one command for the word `cards`", () => {
    const queue: ReviewQueue = ready.reviews();
    const [one, two] = queue.samples;
    if (!one || !two) {
      throw new Error("the invented store has two cards of a sample");
    }
    const sent = (id: number, mark: string, as: "right" | "wrong") =>
      [{ type: "sent" as const, decision: { type: "sample" as const, id, mark, as, cause: as === "wrong" ? ("person" as const) : null, seconds: 9 } }, { type: "saved" as const }];
    drawnReview([...sent(one.id, one.mark, "right"), ...sent(two.id, two.mark, "wrong")].reduce(reviewReducer, startReview(queue, "samples")));
    expect(screen.getByText(`fsh review decide --type sample --answers '${one.id}.${one.mark}=right/9 ${two.id}.${two.mark}=wrong:person/9'`)).toBeVisible();
    expect(screen.getByText("Paste it in a terminal of your own, read the list and type cards.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Right" })).toBeNull();
  });
  it("have no buttons below a program", () => {
    drawnReview(startReview({ ...ready.reviews(), can_answer: false }, "samples"));
    expect(["Right", "Wrong", "Cannot be told"].map((name) => screen.queryByRole("button", { name }))).toEqual([null, null, null]);
  });
});

describe("Improvement", () => {
  const status = ready.improve();
  it("is empty while nothing is judged, also when there are versions, and says what is broken all the same", () => {
    improvement({ ...status, periods: [] });
    expect(screen.getByText("There is nothing to measure yet")).toBeVisible();
    expect(screen.getByText("Needs a repair")).toBeVisible();
    expect(screen.queryByText(/of the last/)).toBeNull();
  });
  it("says that an agent has checked, too, as soon as one of its answers counts", () => {
    const first = status.periods.findIndex((period) => period.skill === "fsh-cards");
    improvement({ ...status, periods: status.periods.map((period, index) => (index === first ? { ...period, by_you: period.judged - 1 } : period)) });
    expect(screen.getByText(/cards that you and an agent checked were right/)).toBeVisible();
  });
  it("tells of a gate how the mistake went before and now", () => {
    improvement({ ...status, gates: [{ skill: "fsh-cards", version: "c41b90d", at: "2026-12-01T10:00:00Z", wins: 2, losses: 3, cases: 188, mistake: { runs: 9, old: 1, new: 8 }, passed: true }] });
    expect(screen.getByText("Worse in 3, better in 2 of 188 cases; the mistake solved 1 of 9 times before, 8 of 9 now")).toBeVisible();
  });
});
