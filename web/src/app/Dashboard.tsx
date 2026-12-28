import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FshApi, HelperStatus } from "../contract/fsh";
import { isScenario, scenarios, type ScenarioName } from "../mocks/scenarios";
import { TODAY } from "../mocks/world";
import { NavigationProvider, Notice, Screen, Text, TextLink } from "../primitives";
import { Card } from "../screens/card/Card";
import { GraphScreen, GraphStart } from "../screens/graph/GraphScreen";
import { Improvement } from "../screens/improvement/Improvement";
import { Overview } from "../screens/overview/Overview";
import { paths } from "../screens/paths";
import { People } from "../screens/people/People";
import { Review } from "../screens/review/Review";
import type { Tab } from "../screens/review/state";
import { Search } from "../screens/search/Search";
import { readSearch } from "../screens/search/state";
import { ShellView, type ScreenName, type ThemeChoice } from "../screens/shell/ShellView";
import { Sources } from "../screens/sources/Sources";
import { navigate, replace, type Place } from "./router";

// The clickable prototype: the screens with their behaviour on a mock API. ?scenario=<name> picks
// the API (src/mocks/scenarios.ts) and stays in the address while you click through.

interface PrototypeProps {
  place: Place;
  theme: ThemeChoice;
  onTheme: (theme: ThemeChoice) => void;
}

export function Prototype(props: PrototypeProps) {
  const asked = new URLSearchParams(props.place.search).get("scenario") ?? "ready";
  const scenario = isScenario(asked) ? asked : "ready";
  return <Scenario key={scenario} scenario={scenario} {...props} />;
}

const TABS: readonly string[] = ["people", "contradictions", "samples", "settled"] satisfies Tab[];
const isTab = (name: string): name is Tab => TABS.includes(name);

function Scenario({ scenario, place, theme, onTheme }: PrototypeProps & { scenario: ScenarioName }) {
  const [api] = useState(() => scenarios[scenario]());
  const { helper, waiting, countAgain } = useShell(api);
  const [searchText, setSearchText] = useState("");
  const [lastSearch, setLastSearch] = useState(paths.search());
  const [screen = "", first, second] = place.path.split("/").filter(Boolean).map(decodeURIComponent);

  const href = useCallback(
    (to: string) => (scenario === "ready" ? to : `${to}${to.includes("?") ? "&" : "?"}scenario=${scenario}`),
    [scenario],
  );
  const navigation = useMemo(() => ({ href, go: (to: string) => navigate(href(to)) }), [href]);
  const { go } = navigation;
  const keepSearch = useCallback(
    (address: string) => {
      setLastSearch(address);
      replace(href(address));
    },
    [href],
  );
  useFocusOnVisit(place.visit);

  const page = (): { name: ScreenName | null; node: React.ReactNode } => {
    const key = place.visit;
    const helperRuns = helper?.running ?? true;
    if (screen === "") {
      return { name: "overview", node: <Overview api={api} onSearch={(text) => go(paths.search(text))} /> };
    }
    if (screen === "search") {
      return { name: "search", node: <Search key={key} api={api} start={readSearch(place.search)} helperRuns={helperRuns} onAddress={keepSearch} /> };
    }
    if (screen === "card" && /^\d+$/.test(first ?? "")) {
      return { name: "card", node: <Card key={first} api={api} id={Number(first)} back={lastSearch} /> };
    }
    if (screen === "people") {
      return { name: "people", node: <People api={api} id={first ?? null} /> };
    }
    if (screen === "graph") {
      return { name: "graph", node: first ? <GraphScreen key={first} api={api} node={first} today={TODAY} onOpen={go} /> : <GraphStart api={api} /> };
    }
    if (screen === "sources") {
      return { name: "sources", node: <Sources api={api} today={TODAY} /> };
    }
    if (screen === "review" && (first === undefined || isTab(first))) {
      const tab = first ?? "people";
      return {
        name: "review",
        node: (
          <Review
            key={key}
            api={api}
            tab={tab}
            id={second === undefined ? null : Number(second)}
            onTab={(next) => go(next === "settled" ? paths.settled : paths.review(next))}
            onDecided={countAgain}
          />
        ),
      };
    }
    if (screen === "improvement") {
      return { name: "improvement", node: <Improvement api={api} /> };
    }
    return { name: null, node: <NoPage /> };
  };

  const { name, node } = page();
  return (
    <NavigationProvider value={navigation}>
      <ShellView
        screen={name}
        helper={helper}
        waiting={waiting}
        theme={theme}
        onTheme={onTheme}
        searchText={searchText}
        onSearchText={setSearchText}
        onSearch={() => {
          setSearchText("");
          go(paths.search(searchText));
        }}
      >
        {node}
      </ShellView>
    </NavigationProvider>
  );
}

/** What the frame itself shows: the helper process, and how much waits for the owner. */
function useShell(api: FshApi) {
  const [helper, setHelper] = useState<HelperStatus | null>(null);
  const [waiting, setWaiting] = useState(0);
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    const control = new AbortController();
    // Without an answer the frame stays as it is; the screen itself says what is wrong.
    api.helper(control.signal).then(({ data }) => setHelper(data), () => undefined);
    return () => control.abort();
  }, [api]);
  useEffect(() => {
    const control = new AbortController();
    api.reviews(control.signal).then(({ data }) => setWaiting(data.waiting.person + data.waiting.contradiction + data.waiting.sample), () => undefined);
    return () => control.abort();
  }, [api, asked]);
  return { helper, waiting, countAgain: useCallback(() => setAsked((old) => old + 1), []) };
}

/** After a navigation the focus goes to the new screen, unless a field in it has taken it. */
function useFocusOnVisit(visit: number) {
  const last = useRef(visit);
  useEffect(() => {
    if (last.current !== visit) {
      last.current = visit;
      const content = document.getElementById("content");
      if (content && !content.contains(document.activeElement)) {
        content.focus();
      }
    }
  }, [visit]);
}

function NoPage() {
  return (
    <Screen title="Nothing is at this address">
      <Notice title="The address may be from another version">
        <Text>Everything can be found from the overview or by searching.</Text>
        <TextLink to={paths.overview} label="Go to the overview" />
      </Notice>
    </Screen>
  );
}
