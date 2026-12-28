import { useCallback, useState } from "react";
import type { FshApi } from "../../contract/fsh";
import { useLoad } from "../load";
import { CardView, type CardData } from "./CardView";

/** So many quotes at first; a card can have hundreds. */
export const QUOTES = 8;

export function Card({ api, id, back }: { api: FshApi; id: number; back: string }) {
  const [quotes, setQuotes] = useState(QUOTES);
  const { load, retry } = useLoad(
    useCallback(
      async (signal: AbortSignal): Promise<CardData> => {
        const [card, timeline, contradictions] = await Promise.all([
          api.card(id, signal),
          api.timeline(`card:${id}`, signal),
          api.contradictions(id, signal),
        ]);
        return { card: card.data, timeline: timeline.data, contradictions: contradictions.data };
      },
      [api, id],
    ),
  );
  return <CardView id={id} load={load} onRetry={retry} back={back} quotes={quotes} onMoreQuotes={() => setQuotes(quotes + 50)} />;
}
