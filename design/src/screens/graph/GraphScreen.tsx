import { useCallback, useState } from "react";
import type { FshApi } from "../../contract/fsh";
import { capital, plain } from "../format";
import { useLoad } from "../load";
import { GraphStartView, GraphView, startControls, type GraphControls } from "./GraphView";
import { LIMIT, since } from "./state";

export interface GraphScreenProps {
  api: FshApi;
  node: string;
  /** Today, to count a period back from. */
  today: string;
  onOpen: (to: string) => void;
}

export function GraphScreen({ api, node, today, onOpen }: GraphScreenProps) {
  const [controls, setControls] = useState<GraphControls>(startControls);
  const depth = controls.depth === "2" ? 2 : 1;
  const from = since(controls.period, today);
  const { load, retry } = useLoad(
    useCallback(
      async (signal: AbortSignal) => (await api.graph({ node, depth, from, limit: LIMIT }, signal)).data,
      [api, node, depth, from],
    ),
  );
  return (
    <GraphView
      node={node}
      load={load}
      onRetry={retry}
      controls={controls}
      onControls={(changed) => setControls((old) => ({ ...old, ...changed }))}
      onOpen={onOpen}
    />
  );
}

export function GraphStart({ api }: { api: FshApi }) {
  const { load, retry } = useLoad(
    useCallback(
      async (signal: AbortSignal) =>
        (await api.people(signal)).data.persons
          .filter((row) => row.cards > 0)
          .sort((a, b) => b.cards - a.cards)
          .slice(0, 8)
          .map((row) => ({ id: row.id, name: row.canonical_name, cards: row.cards, work: [capital(plain(row.profession)), row.affiliation].filter(Boolean).join(", ") })),
      [api],
    ),
  );
  return <GraphStartView load={load} onRetry={retry} />;
}
