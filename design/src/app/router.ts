import { useSyncExternalStore } from "react";

// The prototype's router: the address bar, navigate() and replace(). The developer replaces it with
// the app's own (the Next.js App Router, React Router).

export interface Place {
  path: string;
  search: string;
  /** Another number on every navigation, also to the same address: the screen starts anew. */
  visit: number;
}

const listeners = new Set<() => void>();
let current: Place = { path: window.location.pathname, search: window.location.search, visit: 0 };

function changed(): void {
  current = { path: window.location.pathname, search: window.location.search, visit: current.visit + 1 };
  for (const listener of listeners) {
    listener();
  }
}

window.addEventListener("popstate", changed);

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useLocation(): Place {
  return useSyncExternalStore(subscribe, () => current);
}

export function navigate(to: string): void {
  window.history.pushState(null, "", to);
  window.scrollTo(0, 0);
  changed();
}

/** Writes the address of what is on the screen already; nothing is drawn again. */
export function replace(to: string): void {
  window.history.replaceState(null, "", to);
}
