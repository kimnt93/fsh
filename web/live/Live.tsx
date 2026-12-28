import { useEffect, useMemo, useState } from "react";
import { Dashboard } from "../src/app/Dashboard";
import { useLocation } from "../src/app/router";
import { useTheme } from "../src/app/theme";
import type { LockedWhy } from "../src/screens/shell/Locked";
import { createClient } from "./client";
import { isKeyEvent, type Door, type Fetch } from "./door";

/** The dashboard on the real store. A new key, from a new link or from another tab, starts it anew. */
export function Live({ door, fetch }: { door: Door; fetch: Fetch }) {
  const place = useLocation();
  const [theme, setTheme] = useTheme();
  const [round, setRound] = useState(0);
  const [locked, setLocked] = useState<{ round: number; why: LockedWhy } | null>(null);
  const [byProgram, setByProgram] = useState(false);
  const api = useMemo(
    () =>
      createClient({
        fetch,
        key: () => door.key(),
        onLocked: () => setLocked({ round, why: door.why() }),
        onAsksAs: (caller) => setByProgram(caller !== "person"),
        place: { storage: () => window.localStorage, locks: navigator.locks },
      }),
    [door, fetch, round],
  );
  useEffect(() => {
    const again = () => setRound((old) => old + 1);
    const link = () => {
      if (door.enter()) {
        again();
      }
    };
    const stored = (event: StorageEvent) => {
      if (isKeyEvent(event)) {
        again();
      }
    };
    window.addEventListener("hashchange", link);
    window.addEventListener("storage", stored);
    return () => {
      window.removeEventListener("hashchange", link);
      window.removeEventListener("storage", stored);
    };
  }, [door]);
  return (
    <Dashboard
      key={round}
      api={api}
      place={place}
      theme={theme}
      onTheme={setTheme}
      today={new Date().toISOString().slice(0, 10)}
      locked={locked?.round === round ? locked.why : null}
      byProgram={byProgram}
    />
  );
}
