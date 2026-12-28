import { useCallback, useState } from "react";
import { isScenario, scenarios, type ScenarioName } from "../mocks/scenarios";
import { TODAY } from "../mocks/world";
import { Dashboard, type DashboardProps } from "./Dashboard";

// The clickable prototype: the screens with their behaviour on a mock API. ?scenario=<name> picks
// the API (src/mocks/scenarios.ts) and stays in the address while you click through.

type PrototypeProps = Pick<DashboardProps, "place" | "theme" | "onTheme">;

export function Prototype(props: PrototypeProps) {
  const asked = new URLSearchParams(props.place.search).get("scenario") ?? "ready";
  const scenario = isScenario(asked) ? asked : "ready";
  return <Scenario key={scenario} scenario={scenario} {...props} />;
}

function Scenario({ scenario, ...props }: PrototypeProps & { scenario: ScenarioName }) {
  const [api] = useState(() => scenarios[scenario]());
  const href = useCallback(
    (to: string) => (scenario === "ready" ? to : `${to}${to.includes("?") ? "&" : "?"}scenario=${scenario}`),
    [scenario],
  );
  return <Dashboard {...props} api={api} today={TODAY} href={href} />;
}
