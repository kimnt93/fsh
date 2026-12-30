import type { Gap, ImproveStatus, Run, Sites, Stats, Waiting } from "../../contract/fsh";
import {
  Badge,
  Button,
  Columns,
  Command,
  Facts,
  List,
  ListRow,
  Screen,
  SearchField,
  Section,
  Stack,
  SupportHistogram,
  Text,
  TextLink,
} from "../../primitives";
import { capital, count, day, moment, some } from "../format";
import type { Load } from "../load";
import { paths } from "../paths";
import { Loaded } from "../shared";

export interface OverviewData {
  stats: Stats;
  runs: Run[];
  gaps: Gap[];
  sites: Sites;
  improve: ImproveStatus;
  waiting: Waiting;
}

export interface OverviewProps {
  load: Load<OverviewData>;
  onRetry: () => void;
  text: string;
  onText: (text: string) => void;
  onSearch: () => void;
}

export function OverviewView({ load, onRetry, text, onText, onSearch }: OverviewProps) {
  return (
    <Screen title="Overview" quietTitle>
      <Stack gap={2}>
        <Stack direction="row" gap={2} align="end">
          <SearchField label="What do you want to know?" size="large" placeholder="Selling a breakout" value={text} onChange={onText} onEnter={onSearch} slash />
          <Button label="Search" size="large" onPress={onSearch} />
        </Stack>
      </Stack>
      <Loaded what="The overview" load={load} onRetry={onRetry}>
        {(data) => (data.stats.tables["knowledge_cards"] ? <Full data={data} /> : <FirstStart />)}
      </Loaded>
    </Screen>
  );
}

const VERDICTS: Record<Gap["verdict"], string> = { no_answer: "Nothing found", weak_answer: "Only a weak answer", conflicting: "Answers that do not agree" };

function Full({ data }: { data: OverviewData }) {
  const { stats, runs, gaps } = data;
  const { open, explained } = data.waiting.contradictions;
  const estimate = stats.support_estimate;
  const table = (name: string) => count(stats.tables[name] ?? 0);
  return (
    <Columns
      main={
        <>
          <Waits data={data} />
          <Section title="Where the claims stand" note={`${table("knowledge_cards")} cards by their support today`}>
            <SupportHistogram label="Cards by support" bins={stats.cards_by_support} />
            {estimate ? (
              <Text variant="small" tone="muted">{`Worked out from ${count(estimate.looked_at)} of ${count(estimate.of)} cards.`}</Text>
            ) : null}
            <Text variant="small" tone="muted">
              Support says how well this store backs a claim, not whether it is true. 50 is the middle: nobody has spoken, or both sides weigh the same.
            </Text>
          </Section>
          <Section title="Questions without a good answer" note={`${some(stats.open_gaps, "open one")}; they decide what is read next`}>
            <List label="Questions without a good answer">
              {gaps.slice(0, 5).map((gap) => (
                <ListRow
                  key={gap.id}
                  title={gap.query}
                  to={paths.search(gap.query)}
                  trailing={
                    <Text variant="small" tone="muted">{`asked ${some(gap.asked_count, "time")}`}</Text>
                  }
                >
                  <Text variant="small" tone="muted">
                    {VERDICTS[gap.verdict]}
                  </Text>
                </ListRow>
              ))}
            </List>
          </Section>
        </>
      }
      side={
        <>
          <Section title="In the store">
            <Facts
              items={[
                { label: "Cards", value: table("knowledge_cards") },
                { label: "Quotes", value: table("card_citations") },
                { label: "People", value: <TextLink to={paths.people} label={table("persons")} /> },
                { label: "Texts read", value: table("contents") },
                { label: "Contradictions", value: <TextLink to={paths.review("contradictions")} label={`${count(open)} open, ${count(explained)} explained`} /> },
              ]}
            />
          </Section>
          <Precision improve={data.improve} />
          <Section title="Last runs">
            <List label="Last runs">
              {runs.slice(0, 5).map((run) => (
                <ListRow key={run.id} title={<Text lines={3}>{run.goal ?? "Without a goal"}</Text>} trailing={<Outcome run={run} />}>
                  <Text variant="small" tone="muted">{`${moment(run.started_at)} · ${run.skill}`}</Text>
                </ListRow>
              ))}
            </List>
          </Section>
        </>
      }
    />
  );
}

function Waits({ data }: { data: OverviewData }) {
  const { sites, improve } = data;
  const waiting = data.waiting.for_the_owner;
  const stopped = sites.sites.filter((site) => site.state === "stopped");
  const rows = [
    waiting.person > 0
      ? { key: "person", title: `${some(waiting.person, "question")} about who somebody is`, to: paths.review("people"), text: "An agent has a proposal; only you can settle it." }
      : null,
    waiting.contradiction > 0
      ? { key: "contradiction", title: some(waiting.contradiction, "contradiction"), to: paths.review("contradictions"), text: "Two cards say the opposite. When is each one right?" }
      : null,
    waiting.sample > 0
      ? { key: "sample", title: `${some(waiting.sample, "card")} to check`, to: paths.review("samples"), text: "Drawn at random, to measure how often the cards are right." }
      : null,
    ...stopped.map((site) => ({ key: site.site, title: `Reading ${site.site} has stopped`, to: paths.sources, text: capital(site.why ?? "") })),
    ...improve.broken.map((one) => ({ key: `broken ${one.site}`, title: `Reading ${one.site} no longer works`, to: paths.improvement, text: capital(one.what) })),
  ].filter((row) => row !== null);
  return (
    <Section title="Waits for you">
      {rows.length === 0 ? (
        <Text>Nothing. The agents go on by themselves.</Text>
      ) : (
        <List label="Waits for you">
          {rows.map((row) => (
            <ListRow key={row.key} title={row.title} to={row.to}>
              <Text variant="small" tone="muted" lines={3}>
                {row.text}
              </Text>
            </ListRow>
          ))}
        </List>
      )}
    </Section>
  );
}

function Precision({ improve }: { improve: ImproveStatus }) {
  const last = improve.periods.filter((period) => period.skill === "fsh-cards").at(-1);
  if (last === undefined) {
    return null;
  }
  const holds = last.high >= improve.line;
  return (
    <Section title="Cards that are right">
      <Stack gap={1}>
        <Text variant="lead">{`${last.right} of ${last.judged} that ${last.by_you === last.judged ? "you" : "you and an agent"} checked since ${day(last.from)}`}</Text>
        <Text variant="small" tone="muted">
          {holds ? `The true share lies between ${last.low} and ${last.high} %; the line is ${improve.line} %.` : `Below the line of ${improve.line} %.`}
        </Text>
        <TextLink to={paths.improvement} label="Month by month" />
      </Stack>
    </Section>
  );
}

function Outcome({ run }: { run: Run }) {
  if (run.outcome === null) {
    return <Badge label="Running" tone="outline" />;
  }
  return run.outcome === "success" ? <Text variant="small">Done</Text> : <Badge label={run.outcome === "partial" ? "Stopped early" : "Failed"} tone="danger" />;
}

function FirstStart() {
  return (
    <Section title="Nothing has been read yet" note="Three steps in a terminal, then this page fills by itself">
      <List label="First steps" ordered>
        <ListRow title="Say what interests you">
          <Text tone="muted">A topic, an address or a person. An agent looks for the texts and reads them.</Text>
          <Command>fsh explore add "pairs trading"</Command>
        </ListRow>
        <ListRow title="Name somebody whose rules you want to know">
          <Text tone="muted">Any page of theirs is enough; the agent looks for the other ones and asks you when it is not sure.</Text>
          <Command>fsh explore add PROFILE-URL --person</Command>
        </ListRow>
        <ListRow title="See which sites may be read">
          <Text tone="muted">Open sources work at once. The others stay off until you turn them on.</Text>
          <TextLink to={paths.sources} label="Go to the sources" />
        </ListRow>
      </List>
    </Section>
  );
}
