import { useCallback, useEffect, useReducer } from "react";
import { CommandError } from "../contract/fsh";

// How every screen gets its data: one state with three shapes and one hook that moves it. A view
// takes a Load and draws it; it never calls a command itself.

export interface Problem {
  message: string;
  hint: string | null;
  /** False when the same question gets the same answer: the thing does not exist. */
  retry: boolean;
  code: string;
}

export type Load<T> = { status: "loading"; slow: boolean } | { status: "error"; problem: Problem } | { status: "ready"; data: T };

export type LoadEvent<T> = { type: "started" } | { type: "slow" } | { type: "failed"; problem: Problem } | { type: "loaded"; data: T };

/** After this time the screen says that it is still waiting. */
export const SLOW_MS = 3_000;

export const loading: Load<never> = { status: "loading", slow: false };

export function loadReducer<T>(state: Load<T>, event: LoadEvent<T>): Load<T> {
  switch (event.type) {
    case "started":
      return loading;
    case "slow":
      return state.status === "loading" ? { status: "loading", slow: true } : state;
    case "failed":
      return { status: "error", problem: event.problem };
    case "loaded":
      return { status: "ready", data: event.data };
  }
}

const FINAL = ["NOT_FOUND", "USAGE", "UNSUPPORTED"];

export function problemOf(error: unknown): Problem {
  if (error instanceof CommandError) {
    return { message: error.message, hint: error.hint, code: error.code, retry: !FINAL.includes(error.code) };
  }
  return { message: "the answer could not be read", hint: null, code: "INTERNAL", retry: true };
}

export const isCancelled = (error: unknown) => error instanceof DOMException && error.name === "AbortError";

/** Runs `ask` when the screen opens and when `ask` changes; cancels it when the screen closes. */
export function useLoad<T>(ask: (signal: AbortSignal) => Promise<T>): { load: Load<T>; retry: () => void } {
  const [{ load, attempt }, dispatch] = useReducer(
    (state: { load: Load<T>; attempt: number }, event: LoadEvent<T> | { type: "again" }) =>
      event.type === "again" ? { load: loading, attempt: state.attempt + 1 } : { ...state, load: loadReducer(state.load, event) },
    { load: loading, attempt: 0 },
  );
  useEffect(() => {
    const control = new AbortController();
    dispatch({ type: "started" });
    const timer = setTimeout(() => dispatch({ type: "slow" }), SLOW_MS);
    ask(control.signal)
      .then(
        (data) => dispatch({ type: "loaded", data }),
        (error: unknown) => {
          if (!isCancelled(error)) {
            dispatch({ type: "failed", problem: problemOf(error) });
          }
        },
      )
      .finally(() => clearTimeout(timer));
    return () => {
      clearTimeout(timer);
      control.abort();
    };
  }, [ask, attempt]);
  const retry = useCallback(() => dispatch({ type: "again" }), []);
  return { load, retry };
}
