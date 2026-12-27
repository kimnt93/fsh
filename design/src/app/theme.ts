import { useLayoutEffect, useState, useSyncExternalStore } from "react";
import type { ThemeChoice } from "../screens/shell/ShellView";

// Light or dark: what the system says, until somebody picks one. ?theme=dark picks it by address.

const query = () => (typeof window.matchMedia === "function" ? window.matchMedia("(prefers-color-scheme: dark)") : null);

function subscribe(listener: () => void): () => void {
  const media = query();
  media?.addEventListener("change", listener);
  return () => media?.removeEventListener("change", listener);
}

export function useTheme(): [ThemeChoice, (theme: ThemeChoice) => void] {
  const [choice, setChoice] = useState<ThemeChoice>(() => {
    const asked = new URLSearchParams(window.location.search).get("theme");
    return asked === "dark" || asked === "light" ? asked : "system";
  });
  const systemDark = useSyncExternalStore(subscribe, () => query()?.matches ?? false);
  const dark = choice === "dark" || (choice === "system" && systemDark);
  // Before the first paint, so that a dark page does not flash light.
  useLayoutEffect(() => {
    document.documentElement.dataset["theme"] = dark ? "dark" : "light";
  }, [dark]);
  return [choice, setChoice];
}
