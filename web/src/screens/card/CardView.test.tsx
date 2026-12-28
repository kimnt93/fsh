import { cleanup, render, screen } from "@testing-library/react";
import { readyWorld } from "../../mocks/sets";
import { createStore } from "../../mocks/store";
import type { Load } from "../load";
import { CardView, type CardData } from "./CardView";

afterEach(cleanup);

it("says how many people and texts the quotes in the list have, not what counts for the card", () => {
  const store = createStore(readyWorld());
  const card = store.card(40);
  const people = new Set(card.why.map((one) => one.person.id).filter(Boolean)).size;
  const texts = new Set(card.why.map((one) => one.content_id)).size;
  // The command leaves out who speaks against the card, and what was taken back.
  const load: Load<CardData> = { status: "ready", data: { card: { ...card, stats: { ...card.stats, persons: 0, contents: 0 } }, timeline: store.timeline("card:40"), contradictions: [] } };
  render(<CardView id={40} load={load} onRetry={() => undefined} back="/search" quotes={8} onMoreQuotes={() => undefined} />);
  expect(people).toBeGreaterThan(1);
  expect(screen.getByText(`${people} people in ${texts} texts, the newest first`)).toBeDefined();
});
