import { useCallback } from "react";
import type { FshApi } from "../../contract/fsh";
import { useLoad } from "../load";
import { ImprovementView } from "./ImprovementView";

export function Improvement({ api }: { api: FshApi }) {
  const { load, retry } = useLoad(useCallback(async (signal: AbortSignal) => (await api.improve(signal)).data, [api]));
  return <ImprovementView load={load} onRetry={retry} />;
}
