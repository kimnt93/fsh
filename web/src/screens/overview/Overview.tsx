import { useCallback, useState } from "react";
import type { FshApi } from "../../contract/fsh";
import { useLoad } from "../load";
import { OverviewView, type OverviewData } from "./OverviewView";

export function Overview({ api, onSearch }: { api: FshApi; onSearch: (text: string) => void }) {
  const [text, setText] = useState("");
  const { load, retry } = useLoad(
    useCallback(
      async (signal: AbortSignal): Promise<OverviewData> => {
        const [stats, audit, runs, gaps, sites, improve, reviews] = await Promise.all([
          api.stats(signal),
          api.audit(signal),
          api.runs(signal),
          api.gaps(signal),
          api.sites(signal),
          api.improve(signal),
          api.reviews(signal),
        ]);
        return {
          stats: stats.data,
          audit: audit.data,
          runs: runs.data.runs,
          gaps: gaps.data.gaps.filter((gap) => gap.status === "open").sort((a, b) => b.asked_count - a.asked_count),
          sites: sites.data,
          improve: improve.data,
          waiting: reviews.data.waiting,
        };
      },
      [api],
    ),
  );
  return <OverviewView load={load} onRetry={retry} text={text} onText={setText} onSearch={() => onSearch(text)} />;
}
