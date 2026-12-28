import { useCallback, useEffect, useReducer } from "react";
import type { FshApi, ReviewQueue } from "../../contract/fsh";
import { problemOf, useLoad } from "../load";
import { ReviewView } from "./ReviewView";
import { reviewReducer, startReview, type Tab } from "./state";

export interface ReviewProps {
  api: FshApi;
  tab: Tab;
  id: number | null;
  onTab: (tab: Tab) => void;
  /** An answer was saved or taken back: the count in the navigation is another one. */
  onDecided: () => void;
}

export function Review({ api, tab, id, onTab, onDecided }: ReviewProps) {
  const { load, retry } = useLoad(useCallback(async (signal: AbortSignal) => (await api.reviews(signal)).data, [api]));
  if (load.status !== "ready") {
    return <ReviewView load={load} onRetry={retry} dispatch={() => undefined} onTab={onTab} />;
  }
  return <Judging api={api} queue={load.data} tab={tab} id={id} onTab={onTab} onDecided={onDecided} />;
}

function Judging({ api, queue, tab, id, onTab, onDecided }: ReviewProps & { queue: ReviewQueue }) {
  const [state, dispatch] = useReducer(reviewReducer, null, () => startReview(queue, tab, id));
  const { step } = state;
  const decision = step.name === "saving" ? step.decision : null;
  useEffect(() => {
    if (decision === null) {
      return;
    }
    // A save is never cancelled: the owner has pressed the button.
    api.decide(decision).then(
      () => {
        dispatch({ type: "saved" });
        onDecided();
      },
      (error: unknown) => dispatch({ type: "failed", problem: problemOf(error) }),
    );
  }, [api, decision, onDecided]);
  return <ReviewView load={{ status: "ready", data: state }} onRetry={() => undefined} dispatch={dispatch} onTab={onTab} />;
}
