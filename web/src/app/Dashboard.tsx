import { Component, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { FshApi, HelperStatus } from "../contract/fsh";
import { NavigationProvider, Notice, Screen, Text, TextLink } from "../primitives";
import { Card } from "../screens/card/Card";
import { GraphScreen, GraphStart } from "../screens/graph/GraphScreen";
import { Improvement } from "../screens/improvement/Improvement";
import { problemOf } from "../screens/load";
import { Overview } from "../screens/overview/Overview";
import { paths } from "../screens/paths";
import { People } from "../screens/people/People";
import { Review } from "../screens/review/Review";
import type { Tab } from "../screens/review/state";
import { ANSWERS } from "../screens/review/watch";
import { Search } from "../screens/search/Search";
import { readSearch } from "../screens/search/state";
import { ProblemNotice } from "../screens/shared";
import { Locked, type LockedWhy } from "../screens/shell/Locked";
import { ShellView, type ScreenName, type ThemeChoice } from "../screens/shell/ShellView";
import { Sources } from "../screens/sources/Sources";
import { navigate, replace, type Place } from "./router";

// The frame of the app: which screen an address shows, the ways between them, and a net under each.
// It has two users: the prototype gives it the invented store, live/ gives it the real one.

export interface DashboardProps {
  api: FshApi;
  place: Place;
  theme: ThemeChoice;
  onTheme: (theme: ThemeChoice) => void;
  /** Today as a day, to count back from. */
  today: string;
  /** What the address bar shows for a place; the prototype keeps its scenario there. */
  href?: (to: string) => string;
  /** The server does not answer this page: this stands in the place of every screen. */
  locked?: LockedWhy | null;
  byProgram?: boolean;
}

const same = (to: string) => to;
const TABS: readonly string[] = ["people", "contradictions", "samples", "settled"] satisfies Tab[];
const isTab = (name: string): name is Tab => TABS.includes(name);
/** As the server takes it; a longer one is no card and would lose its last digits here. */
const isNumber = (text: string | undefined): text is string => /^[1-9]\d{0,14}$/.test(text ?? "");

/** The parts of a path; null when it holds a broken % sign. */
function partsOf(path: string): string[] | null {
  try {
    return path.split("/").filter(Boolean).map(decodeURIComponent);
  } catch {
    return null;
  }
}

export function Dashboard({ api, place, theme, onTheme, today, href = same, locked = null, byProgram = false }: DashboardProps) {
  const { helper, waiting, countAgain } = useShell(api, place.visit);
  const [searchText, setSearchText] = useState("");
  const [lastSearch, setLastSearch] = useState(paths.search());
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

  const page = (): { name: ScreenName | null; node: ReactNode } => {
    const parts = partsOf(place.path);
    const [screen = "", first, second] = parts ?? [];
    const key = place.visit;
    const helperRuns = helper?.running ?? true;
    if (parts?.length === 0) {
      return { name: "overview", node: <Overview api={api} onSearch={(text) => go(paths.search(text))} /> };
    }
    if (screen === "search") {
      return { name: "search", node: <Search key={key} api={api} start={readSearch(place.search)} helperRuns={helperRuns} onAddress={keepSearch} /> };
    }
    if (screen === "card" && isNumber(first)) {
      return { name: "card", node: <Card key={first} api={api} id={Number(first)} back={lastSearch} /> };
    }
    if (screen === "people") {
      return { name: "people", node: <People api={api} id={first ?? null} /> };
    }
    if (screen === "graph") {
      return { name: "graph", node: first ? <GraphScreen key={first} api={api} node={first} today={today} onOpen={go} /> : <GraphStart api={api} /> };
    }
    if (screen === "sources") {
      return { name: "sources", node: <Sources api={api} today={today} /> };
    }
    if (screen === "review" && (first === undefined || isTab(first))) {
      return {
        name: "review",
        node: (
          <Review
            key={key}
            api={api}
            tab={first ?? "people"}
            id={isNumber(second) ? Number(second) : null}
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
        byProgram={byProgram}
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
        {locked === null ? <Net visit={place.visit}>{node}</Net> : <Locked why={locked} />}
      </ShellView>
    </NavigationProvider>
  );
}

/** Under a screen that cannot be drawn: the frame stays, and the accepted error state takes its place. */
class Net extends Component<{ visit: number; children: ReactNode }, { fell: boolean; visit: number }> {
  override state = { fell: false, visit: this.props.visit };

  /** The next address gets a new try. */
  static getDerivedStateFromProps({ visit }: { visit: number }, state: { visit: number }) {
    return visit === state.visit ? null : { fell: false, visit };
  }

  static getDerivedStateFromError() {
    return { fell: true };
  }

  override render() {
    if (!this.state.fell) {
      return this.props.children;
    }
    return (
      <Screen title="This screen">
        <ProblemNotice what="This screen" problem={problemOf(null)} onRetry={() => this.setState({ fell: false })} />
      </Screen>
    );
  }
}

/** One question of the frame is asked again after this time, with the next screen. */
const COUNT_AGAIN_MS = 60_000;

/** What the frame itself shows: the helper process, and how much waits for the owner. */
function useShell(api: FshApi, visit: number) {
  const [helper, setHelper] = useState<HelperStatus | null>(null);
  const [waiting, setWaiting] = useState(0);
  const [asked, setAsked] = useState(0);
  const counted = useRef({ api, asked: -1, at: 0 });

  useEffect(() => {
    const control = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    // Without an answer the frame stays as it is; the screen itself says what is wrong. The first question
    // of a screen starts the helper process, so only a second "it does not run" is worth a line.
    const ask = (again: boolean) => {
      api.helper(control.signal).then(
        ({ data }) => {
          if (data.running || again) {
            setHelper(data);
          }
          if (!data.running) {
            timer = setTimeout(() => ask(true), again ? 15_000 : 1_500);
          }
        },
        () => undefined,
      );
    };
    ask(false);
    return () => {
      clearTimeout(timer);
      control.abort();
    };
  }, [api, visit]);

  useEffect(() => {
    const last = counted.current;
    if (last.api === api && last.asked === asked && Date.now() - last.at < COUNT_AGAIN_MS) {
      return undefined;
    }
    const control = new AbortController();
    api.waiting(control.signal).then(
      ({ data }) => {
        counted.current = { api, asked, at: Date.now() };
        setWaiting(Object.values(data.for_the_owner).reduce((sum, one) => sum + one, 0));
      },
      () => undefined,
    );
    return () => control.abort();
  }, [api, asked, visit]);
  const countAgain = useCallback(() => setAsked((old) => old + 1), []);
  // Back from the terminal, or from another window: what waits may be stored now.
  useEffect(() => {
    const stored = ({ key }: StorageEvent) => {
      if (key === null || key.startsWith(ANSWERS)) {
        countAgain();
      }
    };
    window.addEventListener("focus", countAgain);
    window.addEventListener("storage", stored);
    return () => {
      window.removeEventListener("focus", countAgain);
      window.removeEventListener("storage", stored);
    };
  }, [countAgain]);
  return { helper, waiting, countAgain };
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
