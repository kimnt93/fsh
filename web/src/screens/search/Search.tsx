import { useEffect, useReducer } from "react";
import type { FshApi } from "../../contract/fsh";
import { SLOW_MS, isCancelled, problemOf } from "../load";
import { SearchView } from "./SearchView";
import { queryOf, searchAddress, searchReducer, type SearchState } from "./state";

/** How long the typing rests before a search starts: with the helper process, and without it. */
export const PAUSE_MS = { helper: 120, alone: 600 } as const;

export interface SearchProps {
  api: FshApi;
  start: SearchState;
  helperRuns: boolean;
  /** The search as an address, on every change: the app shell keeps it for the way back. */
  onAddress: (address: string) => void;
}

export function Search({ api, start, helperRuns, onAddress }: SearchProps) {
  const [state, dispatch] = useReducer(searchReducer, start);
  const { text, filters, limit, attempt } = state;
  const pause = helperRuns ? PAUSE_MS.helper : PAUSE_MS.alone;

  useEffect(() => {
    onAddress(searchAddress(text, filters));
  }, [text, filters, onAddress]);

  useEffect(() => {
    if (text.trim() === "") {
      return undefined;
    }
    const control = new AbortController();
    let slow: ReturnType<typeof setTimeout> | undefined;
    const timer = setTimeout(() => {
      dispatch({ type: "asked" });
      slow = setTimeout(() => dispatch({ type: "slow" }), SLOW_MS);
      api
        .search(queryOf({ text, filters, limit }), control.signal)
        .then(
          (answer) => dispatch({ type: "answered", answer: { result: answer.data, elapsed: answer.meta.elapsed_ms } }),
          (error: unknown) => {
            if (!isCancelled(error)) {
              dispatch({ type: "failed", problem: problemOf(error) });
            }
          },
        )
        .finally(() => clearTimeout(slow));
    }, pause);
    return () => {
      clearTimeout(timer);
      clearTimeout(slow);
      control.abort();
    };
  }, [api, text, filters, limit, attempt, pause]);

  return <SearchView state={state} helperRuns={helperRuns} dispatch={dispatch} />;
}
