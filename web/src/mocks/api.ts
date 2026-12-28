import type { Answer, CommandError, FshApi } from "../contract/fsh";
import type { Store } from "./store";

// The commands with their waiting: each answer after a delay, failures on purpose, and a signal
// that cancels. Nothing leaves the page. A scenario (scenarios.ts) picks the store and the timing.

export interface MockApiOptions {
  store: Store;
  /** ms before each answer; default 60, what the helper process needs. */
  latencyMs?: number;
  /** What answer n (from 0, cancelled calls not counted) is instead: an error, or no answer. */
  failure?: (answer: number, call: keyof FshApi) => CommandError | "hang" | undefined;
}

export function createMockApi({ store, latencyMs = 60, failure }: MockApiOptions): FshApi {
  let answered = 0;

  function answer<T>(call: keyof FshApi, make: () => T, signal?: AbortSignal): Promise<Answer<T>> {
    return new Promise((resolve, reject) => {
      const cancelled = () => new DOMException("The command was cancelled", "AbortError");
      if (signal?.aborted) {
        reject(cancelled());
        return;
      }
      const cancel = () => {
        clearTimeout(timer);
        reject(cancelled());
      };
      const timer = setTimeout(() => {
        signal?.removeEventListener("abort", cancel);
        const failed = failure?.(answered, call);
        answered += 1;
        if (failed === "hang") {
          return;
        }
        if (failed) {
          reject(failed);
          return;
        }
        try {
          resolve({ data: make(), warnings: [], meta: { elapsed_ms: latencyMs } });
        } catch (error) {
          reject(error instanceof Error ? error : new Error(String(error)));
        }
      }, latencyMs);
      signal?.addEventListener("abort", cancel, { once: true });
    });
  }

  return {
    helper: (signal) => answer("helper", store.helper, signal),
    stats: (signal) => answer("stats", store.stats, signal),
    runs: (signal) => answer("runs", store.runs, signal),
    waiting: (signal) => answer("waiting", store.waiting, signal),
    gaps: (signal) => answer("gaps", store.gaps, signal),
    improve: (signal) => answer("improve", store.improve, signal),
    search: (query, signal) => answer("search", () => store.search(query), signal),
    card: (id, signal) => answer("card", () => store.card(id), signal),
    timeline: (node, signal) => answer("timeline", () => store.timeline(node), signal),
    contradictions: (id, signal) => answer("contradictions", () => store.contradictions(id), signal),
    people: (signal) => answer("people", store.people, signal),
    person: (id, signal) => answer("person", () => store.person(id), signal),
    personCards: (id, signal) => answer("personCards", () => store.personCards(id), signal),
    questionsAbout: (id, signal) => answer("questionsAbout", () => store.questionsAbout(id), signal),
    rulebook: (id, signal) => answer("rulebook", () => store.rulebook(id), signal),
    graph: (query, signal) => answer("graph", () => store.graph(query), signal),
    sites: (signal) => answer("sites", store.sites, signal),
    queue: (signal) => answer("queue", store.queue, signal),
    sessions: (signal) => answer("sessions", store.sessions, signal),
    reviews: (signal) => answer("reviews", store.reviews, signal),
    decide: (decision) => answer("decide", () => store.decide(decision)),
    takeBack: (about) => answer("takeBack", () => store.takeBack(about)),
  };
}
