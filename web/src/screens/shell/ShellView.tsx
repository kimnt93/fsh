import type { ReactNode } from "react";
import type { HelperStatus } from "../../contract/fsh";
import { Choice, Command, Frame, Notice, SearchField, Stack, Text } from "../../primitives";
import { paths } from "../paths";

export type ThemeChoice = "system" | "light" | "dark";
export type ScreenName = "overview" | "search" | "card" | "people" | "graph" | "sources" | "review" | "improvement";

export interface ShellProps {
  screen: ScreenName | null;
  /** null until the first answer. */
  helper: HelperStatus | null;
  /** A program has started the dashboard, so it is shown what a program is shown. */
  byProgram?: boolean;
  /** Questions that wait for the owner. */
  waiting: number;
  theme: ThemeChoice;
  onTheme: (theme: ThemeChoice) => void;
  searchText: string;
  onSearchText: (text: string) => void;
  onSearch: () => void;
  children: ReactNode;
}

const PLACES: Partial<Record<ScreenName, string>> = {
  overview: paths.overview,
  search: paths.search(),
  // A card is found by searching, so it belongs to that place.
  card: paths.search(),
  people: paths.people,
  graph: paths.graph(),
  sources: paths.sources,
  review: paths.review(),
  improvement: paths.improvement,
};

/** The page around every screen: where you can go, the search, the helper process. */
export function ShellView(props: ShellProps) {
  const { screen, helper, waiting, theme } = props;
  const own = screen === "overview" || screen === "search";
  return (
    <Frame
      current={screen === null ? null : (PLACES[screen] ?? null)}
      items={[
        { to: paths.overview, label: "Overview" },
        { to: paths.search(), label: "Search" },
        { to: paths.people, label: "People" },
        { to: paths.graph(), label: "Graph" },
        { to: paths.sources, label: "Sources" },
        { to: paths.review(), label: "Review", waiting },
        { to: paths.improvement, label: "Improvement" },
      ]}
      search={
        own ? undefined : (
          <SearchField label="Search the store" placeholder="Search the store" value={props.searchText} onChange={props.onSearchText} onEnter={props.onSearch} slash />
        )
      }
      strip={stripOf(helper, props.byProgram ?? false)}
      foot={
        <Choice
          label="Colors"
          value={theme}
          onChange={props.onTheme}
          options={[
            { value: "system", label: "Auto" },
            { value: "light", label: "Light" },
            { value: "dark", label: "Dark" },
          ]}
        />
      }
    >
      {props.children}
    </Frame>
  );
}

function stripOf(helper: HelperStatus | null, byProgram: boolean): ReactNode {
  const off = helper !== null && !helper.running ? <HelperOff why={helper.why} /> : undefined;
  if (!byProgram) {
    return off;
  }
  return (
    <Stack gap={3}>
      <ByProgram />
      {off}
    </Stack>
  );
}

function ByProgram() {
  return (
    <Notice title="A program has started this dashboard: words of pages stay hidden">
      <Text variant="small">What the browser of fsh has read is not shown to a program: such quotes, addresses and descriptions are empty here. To see everything, type this yourself in a terminal.</Text>
      <Command>fsh dashboard</Command>
    </Notice>
  );
}

function HelperOff({ why }: { why: string }) {
  return (
    <Notice title="The helper process is not running">
      <Text variant="small">{`Every answer is the same as with it, only about a second slower. Why none runs: ${why}. The next question starts one, unless you have switched it off.`}</Text>
      <Command>fsh daemon status</Command>
    </Notice>
  );
}
