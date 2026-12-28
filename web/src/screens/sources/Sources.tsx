import { useCallback } from "react";
import type { FshApi } from "../../contract/fsh";
import { useLoad } from "../load";
import { SourcesView, type SourcesData } from "./SourcesView";

export function Sources({ api, today }: { api: FshApi; today: string }) {
  const { load, retry } = useLoad(
    useCallback(
      async (signal: AbortSignal): Promise<SourcesData> => {
        const [sites, queue, sessions, improve] = await Promise.all([api.sites(signal), api.queue(signal), api.sessions(signal), api.improve(signal)]);
        return { sites: sites.data, queue: queue.data, sessions: sessions.data.sessions, broken: improve.data.broken };
      },
      [api],
    ),
  );
  return <SourcesView load={load} onRetry={retry} onRefresh={retry} today={today} />;
}
