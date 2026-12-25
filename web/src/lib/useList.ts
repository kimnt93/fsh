"use client";

import { useEffect, useState } from "react";

/**
 * The list that `url` answers under `key`. `loading` is true until the answer to the newest question is there; an answer that comes
 * late, after another question, is dropped. A higher `round` asks the same question again. A failed answer leaves the old list.
 */
export function useList<T>(url: string, key: string, round = 0): { items: T[]; loading: boolean } {
  const asked = `${round} ${url}`;
  const [got, setGot] = useState<{ asked: string; items: T[] }>({ asked: "", items: [] });

  useEffect(() => {
    let current = true;
    fetch(url)
      .then((r) => r.json())
      .then((r) => (r.ok ? ((r[key] as T[]) ?? []) : null))
      .catch(() => null)
      .then((items) => {
        if (current) setGot((old) => ({ asked, items: items ?? old.items }));
      });
    return () => {
      current = false;
    };
  }, [url, key, asked]);

  return { items: got.items, loading: got.asked !== asked };
}
