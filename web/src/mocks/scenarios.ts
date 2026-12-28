import { CommandError, type FshApi } from "../contract/fsh";
import { createMockApi } from "./api";
import { emptyWorld, largeWorld, readyWorld } from "./sets";
import { createStore } from "./store";

// The clickable prototype runs on one of these: /?scenario=<name>. The gallery shows each state
// frozen; a scenario shows how a screen gets into the state and out of it.

export const broken = () =>
  new CommandError("INTERNAL", "the database is locked by another program", "close the other program, then try again", 2);

const helperOff = { running: false, why: "FSH_NO_DAEMON=1 is set" } as const;

export const scenarios = {
  ready: () => createMockApi({ store: createStore(readyWorld()) }),
  loading: () => createMockApi({ store: createStore(readyWorld()), failure: () => "hang" }),
  empty: () => createMockApi({ store: createStore(emptyWorld()) }),
  error: () => {
    // The first answer of every command fails, the retry works. The frame asks for the reviews, too,
    // so of those the first two fail.
    const failed = new Map<string, number>();
    return createMockApi({
      store: createStore(readyWorld()),
      failure: (_answer, call) => {
        const times = failed.get(call) ?? 0;
        failed.set(call, times + 1);
        return call !== "helper" && times < (call === "reviews" ? 2 : 1) ? broken() : undefined;
      },
    });
  },
  slow: () => createMockApi({ store: createStore(readyWorld()), latencyMs: 6_000 }),
  large: () => createMockApi({ store: createStore(largeWorld()), latencyMs: 200 }),
  "helper-off": () => createMockApi({ store: createStore({ ...readyWorld(), helper: helperOff }), latencyMs: 800 }),
  "save-fails": () =>
    createMockApi({
      store: createStore(readyWorld()),
      failure: (_answer, call) =>
        call === "decide" ? new CommandError("CONFLICT", "you have already settled this question in a terminal") : undefined,
    }),
} satisfies Record<string, () => FshApi>;

export type ScenarioName = keyof typeof scenarios;

export function isScenario(name: string): name is ScenarioName {
  return Object.hasOwn(scenarios, name);
}
