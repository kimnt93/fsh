import { useEffect } from "react";

// What a screen may know of the window that it stands in.

/** Calls when somebody comes back to this window, or another one has changed what the browser keeps under a name that begins so. */
export function useReturn(kept: string, onReturn: () => void): void {
  useEffect(() => {
    const stored = ({ key }: StorageEvent) => {
      if (key === null || key.startsWith(kept)) {
        onReturn();
      }
    };
    window.addEventListener("focus", onReturn);
    window.addEventListener("storage", stored);
    return () => {
      window.removeEventListener("focus", onReturn);
      window.removeEventListener("storage", stored);
    };
  }, [kept, onReturn]);
}

/** Calls when the window can be seen: now, or as soon as it can. One in the background shows nobody anything. */
export function useSeen(onSeen: () => void): void {
  useEffect(() => {
    const look = () => {
      if (!document.hidden) {
        onSeen();
      }
    };
    look();
    document.addEventListener("visibilitychange", look);
    return () => document.removeEventListener("visibilitychange", look);
  }, [onSeen]);
}

/** What this browser keeps over a reload. Asking for it can fail: a browser may forbid it. */
export const kept = () => window.localStorage;
