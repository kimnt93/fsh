import type { AgentSession, BrokenSteps, QueueItem, Site, Sites } from "../../contract/fsh";
import { Badge, Button, Command, Disclosure, List, ListRow, Meter, Notice, Screen, Section, Stack, Table, Text } from "../../primitives";
import { capital, count, day, daysBetween, moment, plain, some } from "../format";
import type { Load } from "../load";
import { Loaded } from "../shared";
import { CALLS, commandFor, type Row } from "./state";

export interface SourcesData {
  sites: Sites;
  queue: { items: QueueItem[]; total: number };
  sessions: AgentSession[];
  /** Sites whose pages fsh can no longer read, from `fsh improve status`: the overview says the same. */
  broken: BrokenSteps[];
}

export interface SourcesProps {
  load: Load<SourcesData>;
  onRetry: () => void;
  onRefresh: () => void;
  today: string;
}

export function SourcesView({ load, onRetry, onRefresh, today }: SourcesProps) {
  return (
    <Screen
      title="Sources"
      lead="What may be read, how much of today’s allowance is used, and what the reading agent is doing."
      aside={load.status === "ready" ? <Button label="Refresh" variant="secondary" onPress={onRefresh} /> : undefined}
    >
      <Loaded what="The list of sources" load={load} onRetry={onRetry} rows={9}>
        {({ sites, queue, sessions, broken }) => (
          <>
            <SiteTable sites={sites.sites} broken={broken} today={today} />
            <Sessions sessions={sessions} />
            <Queue queue={queue} />
            <Open sites={sites} />
          </>
        )}
      </Loaded>
    </Screen>
  );
}

const ORDER = { stopped: 0, on: 1, off: 2 } as const;

const LOGINS: Record<Site["login"], string> = {
  needed: "Needs a login",
  "if asked": "Only if the site asks",
  "for paid texts": "Only for paid texts",
  none: "Needs none",
};

function State({ site, broken }: { site: Row; broken: BrokenSteps | undefined }) {
  return (
    <Stack gap={1} align="start">
      <Stack direction="row" gap={2} wrap>
        {site.state === "stopped" ? <Badge label="Stopped" tone="danger" /> : site.state === "on" ? <Badge label="On" tone="outline" /> : <Text tone="muted">Off</Text>}
        {broken ? <Badge label="No longer works" tone="danger" /> : null}
      </Stack>
      {site.why ? <Text variant="small">{`${capital(site.why)}.`}</Text> : null}
      {broken ? <Text variant="small">{`${capital(broken.what)}, since ${day(broken.since)}. An agent has to repair how it is read.`}</Text> : null}
    </Stack>
  );
}

function loginLine(site: Row, today: string): string {
  if (site.login_over) {
    return "Has ended";
  }
  if (site.login_ends === null) {
    return LOGINS[site.login];
  }
  const days = daysBetween(today, site.login_ends);
  if (days < 0) {
    return `Ended on ${day(site.login_ends)}`;
  }
  return days <= 14 ? `Ends in ${some(days, "day")}, on ${day(site.login_ends)}` : `Until ${day(site.login_ends)}`;
}

function SiteTable({ sites, broken, today }: { sites: Row[]; broken: BrokenSteps[]; today: string }) {
  const brokenOf = (site: Row) => (site.state === "off" ? undefined : broken.find((one) => one.site === site.site));
  const rank = (site: Row) => ORDER[site.state] - (brokenOf(site) ? 0.5 : 0);
  const on = sites.filter((site) => site.state === "on").length;
  return (
    <Section title="Sites that you must allow" note={on === 0 ? "all are off; each one warns against programs, so only you turn one on" : `${on} of ${sites.length} on`}>
      <Table
        label="Sites that you must allow"
        columns={[{ label: "Site" }, { label: "State" }, { label: "Steps today" }, { label: "Login", tight: true }, { label: "In a terminal", tight: true }]}
        rows={[...sites]
          .sort((a, b) => rank(a) - rank(b))
          .map((site) => {
            const command = commandFor(site, today);
            const soon = site.login_ends !== null && daysBetween(today, site.login_ends) >= 0 && daysBetween(today, site.login_ends) <= 14;
            return {
              id: site.site,
              cells: [
                <Text key="site" weight="bold">
                  {site.site}
                </Text>,
                <State key="state" site={site} broken={brokenOf(site)} />,
                site.state === "off" ? (
                  <Text key="steps" tone="muted">{`${site.steps_limit} allowed`}</Text>
                ) : (
                  <Stack key="steps" gap={1}>
                    <Meter used={site.steps_used} limit={site.steps_limit} unit="steps" />
                    {site.steps_used >= site.steps_limit ? <Text variant="small">All used; goes on tomorrow</Text> : null}
                  </Stack>
                ),
                soon ? <Badge key="login" label={loginLine(site, today)} tone="mark" /> : <Text key="login">{loginLine(site, today)}</Text>,
                <Stack key="command" gap={1} align="start">
                  <Command note={command.note}>{command.text}</Command>
                  {command.also ? (
                    <Text variant="small" tone="muted">
                      {command.also}
                    </Text>
                  ) : null}
                </Stack>,
              ],
            };
          })}
      />
      <Disclosure label="More commands for a site">
        <Stack gap={3} align="start">
          <Command note="What the site says about programs, and what can happen to your account">fsh site warning x</Command>
          <Command note="How it is read, and its limits">fsh site steps x</Command>
          <Command note="Deletes its login here; the site itself is not told">fsh site logout x</Command>
        </Stack>
      </Disclosure>
    </Section>
  );
}

function result(session: AgentSession): string {
  if (session.stopped) {
    return `Stopped: ${session.stopped}`;
  }
  if (session.finished_at === null) {
    return `Reading now, ${some(session.items, "text")} so far`;
  }
  if (session.result === "nothing_new") {
    return "Nothing new";
  }
  return session.result === "not_readable" ? "The page could not be read" : `${some(session.items, session.kind === "cards" ? "card" : "text")}`;
}

function Sessions({ sessions }: { sessions: AgentSession[] }) {
  return (
    <Section title="Sessions of the reading agent" note="it can open pages of the sites that are on, and nothing else">
      {sessions.length === 0 ? (
        <Text tone="muted">None yet.</Text>
      ) : (
        <Table
          label="Sessions of the reading agent"
          columns={[{ label: "Session" }, { label: "Result" }, { label: "Calls", number: true }, { label: "Refused", number: true }, { label: "Program" }]}
          rows={sessions.slice(0, 20).map((session) => ({
            id: String(session.session),
            cells: [
              <Stack key="session" gap={0}>
                <Text weight="bold">{session.kind === "read" ? `Reads ${session.site ?? "a site"}` : "Writes cards"}</Text>
                <Text variant="small" tone="muted">{`${moment(session.started_at)}, number ${session.session}`}</Text>
              </Stack>,
              session.stopped ? (
                <Text key="result" tone="danger">
                  {result(session)}
                </Text>
              ) : (
                result(session)
              ),
              `${session.calls} of ${CALLS}`,
              count(session.blocked),
              `${session.program}, ${session.model}`,
            ],
          }))}
        />
      )}
    </Section>
  );
}

const STATES: Record<QueueItem["status"], string> = { pending: "Waits", in_progress: "Being read", done: "Done", failed: "Failed", deferred: "Later", skipped: "Left out" };

function Queue({ queue }: { queue: SourcesData["queue"] }) {
  return (
    <Section title="Read next" note={queue.total === 0 ? undefined : `${count(queue.total)} in line`}>
      {queue.items.length === 0 ? (
        <Notice title="Nothing is in line">
          <Text>Say what the agents should look for: a topic, an address or a person.</Text>
          <Command>fsh explore add "pairs trading"</Command>
        </Notice>
      ) : (
        <List label="Read next">
          {queue.items.map((item) => (
            <ListRow
              key={item.id}
              title={item.target}
              trailing={item.status === "failed" ? <Badge label="Failed" tone="danger" /> : <Text variant="small">{STATES[item.status]}</Text>}
            >
              <Text variant="small" tone="muted">
                {[plain(item.platform), item.reason, item.last_error].filter(Boolean).join(" · ")}
              </Text>
            </ListRow>
          ))}
        </List>
      )}
    </Section>
  );
}

function Open({ sites }: { sites: Sites }) {
  return (
    <Section title="Open sources" note="they allow programs; a script reads them within these limits">
      <Table
        label="Open sources"
        columns={[{ label: "Source" }, { label: "Addresses" }, { label: "At most", number: true }]}
        rows={sites.open.map((source) => ({
          id: source.source,
          cells: [
            <Text key="source" weight="bold">
              {source.source}
            </Text>,
            source.hosts.map((host) => (host === "*" ? "any page that allows it" : host)).join(", "),
            `${count(source.per_day)} a day, one every ${source.seconds_between} s`,
          ],
        }))}
      />
    </Section>
  );
}
