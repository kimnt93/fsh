import { useCallback, useEffect, useReducer, useState } from "react";
import type { FshApi, ReviewQueue } from "../../contract/fsh";
import { problemOf, useLoad } from "../load";
import { ReviewView } from "./ReviewView";
import { asked, reviewReducer, startReview, type ReviewEvent, type Tab } from "./state";
import { ANSWERS, Watch } from "./watch";

export interface ReviewProps {
  api: FshApi;
  tab: Tab;
  id: number | null;
  onTab: (tab: Tab) => void;
  /** An answer is on the list or was taken from it: the count in the navigation is another one. */
  onDecided: () => void;
}

export function Review({ api, tab, id, onTab, onDecided }: ReviewProps) {
  const { load, retry } = useLoad(useCallback(async (signal: AbortSignal) => (await api.reviews(signal)).data, [api]));
  if (load.status !== "ready") {
    return <ReviewView load={load} onRetry={retry} dispatch={() => undefined} onTab={onTab} />;
  }
  return <Judging api={api} queue={load.data} tab={tab} id={id} onTab={onTab} onDecided={onDecided} />;
}

const seenIn = (watch: Watch, queue: ReviewQueue) => [...queue.persons, ...queue.held.persons.map(({ question }) => question)].filter((row) => watch.saw(row)).map((row) => row.id);

function Judging({ api, queue, tab, id, onTab, onDecided }: ReviewProps & { queue: ReviewQueue }) {
  const [watch] = useState(() => new Watch(() => window.localStorage));
  const [state, dispatch] = useReducer(reviewReducer, null, () => startReview(queue, tab, id, seenIn(watch, queue)));
  const { step } = state;
  const doing = step.name === "saving" ? step.doing : null;
  useEffect(() => {
    if (doing === null) {
      return;
    }
    // Never cancelled: the owner has pressed the button.
    ("decide" in doing ? api.decide(doing.decide) : api.takeBack(doing.takeBack)).then(
      () => {
        dispatch({ type: "saved" });
        onDecided();
      },
      (error: unknown) => dispatch({ type: "failed", problem: problemOf(error) }),
    );
  }, [api, doing, onDecided]);

  useReadAgain(api, useCallback((next) => dispatch({ type: "read", queue: next, saw: seenIn(watch, next) }), [watch]));

  const question = state.queue.can_answer ? asked(state) : undefined;
  const { id: number, mark = null } = question ?? {};
  useEffect(() => {
    if (number === undefined) {
      return undefined;
    }
    // A question in a window that nobody sees has not been looked at.
    const look = () => {
      if (!document.hidden) {
        watch.look({ id: number, mark });
      }
    };
    look();
    document.addEventListener("visibilitychange", look);
    return () => document.removeEventListener("visibilitychange", look);
  }, [watch, number, mark]);

  const act = (event: ReviewEvent) => {
    if (question && event.type === "answered") {
      const seconds = watch.seconds(question);
      watch.see(question);
      dispatch({ ...event, seconds });
      return;
    }
    if (question && event.type === "asked_for_proposal") {
      watch.see(question);
    }
    dispatch(event);
  };
  return <ReviewView load={{ status: "ready", data: state }} onRetry={() => undefined} dispatch={act} onTab={onTab} />;
}

/** Whoever comes back from the terminal sees what is stored now; and what another window has put on the list. */
function useReadAgain(api: FshApi, onRead: (queue: ReviewQueue) => void) {
  useEffect(() => {
    let control = new AbortController();
    const read = () => {
      control.abort();
      control = new AbortController();
      // Without an answer the page stays as it is; the next question to the server says what is wrong.
      api.reviews(control.signal).then(({ data }) => onRead(data), () => undefined);
    };
    const stored = ({ key }: StorageEvent) => {
      if (key === null || key.startsWith(ANSWERS)) {
        read();
      }
    };
    window.addEventListener("focus", read);
    window.addEventListener("storage", stored);
    return () => {
      control.abort();
      window.removeEventListener("focus", read);
      window.removeEventListener("storage", stored);
    };
  }, [api, onRead]);
}
