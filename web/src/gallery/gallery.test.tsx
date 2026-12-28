import { render, screen } from "@testing-library/react";
import design from "../../design.json";
import { gallery } from "./states";

// design.json is the list of states the handoff promises; the gallery must draw exactly those.

const REQUIRED = ["ready", "loading", "empty", "error", "slow", "large", "realtime"];

const declared = Object.entries(design.screens).flatMap(([name, spec]) =>
  Object.entries(spec.states).map(([state, description]) => ({ name, state, description })),
);
const drawn = declared.filter(({ description }) => !description.startsWith("none:"));

describe("the gallery", () => {
  it.each(Object.keys(design.screens))("%s declares every required state", (name) => {
    const states = Object.keys(design.screens[name as keyof typeof design.screens].states);
    expect(REQUIRED.filter((state) => !states.includes(state))).toEqual([]);
  });

  it("draws no state that design.json does not declare", () => {
    const listed = Object.entries(gallery).flatMap(([name, states]) =>
      Object.keys(states).map((state) => `${name}/${state}`),
    );
    expect(listed.sort()).toEqual(drawn.map(({ name, state }) => `${name}/${state}`).sort());
  });

  it.each(drawn)("draws $name $state as one screen with one title", ({ name, state }) => {
    const entry = gallery[name]?.[state];
    expect(entry).toBeDefined();
    render(<>{entry?.render()}</>);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getAllByRole("main")).toHaveLength(1);
  });
});
