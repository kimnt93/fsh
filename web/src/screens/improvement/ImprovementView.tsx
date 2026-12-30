import type { ImproveStatus, PrecisionPeriod } from "../../contract/fsh";
import { Badge, Columns, Command, Disclosure, Intervals, List, ListRow, Notice, Screen, Section, Stack, Table, Text, TextLink, WeekBars } from "../../primitives";
import { count, day, monthName, some } from "../format";
import type { Load } from "../load";
import { paths } from "../paths";
import { Loaded } from "../shared";

export interface ImprovementProps {
  load: Load<ImproveStatus>;
  onRetry: () => void;
}

/** What each instruction is for, in the owner's words. */
const SKILLS: Record<string, string> = {
  "fsh-cards": "Writing cards",
  "fsh-people": "Finding out who somebody is",
  "fsh-answer": "Answering questions",
  "fsh-read": "Reading sites",
  "fsh-improve": "Checking cards",
};
const skillName = (skill: string) => SKILLS[skill] ?? skill;

export function ImprovementView({ load, onRetry }: ImprovementProps) {
  return (
    <Screen title="Improvement" lead="Do the agents still do good work, and what does it cost you?">
      <Loaded what="The numbers" load={load} onRetry={onRetry}>
        {(status) => (status.periods.length === 0 ? <Unmeasured status={status} /> : <Full status={status} />)}
      </Loaded>
    </Screen>
  );
}

/** Nothing is judged yet. What needs a repair is told all the same. */
function Unmeasured({ status }: { status: ImproveStatus }) {
  return (
    <>
      <Nothing line={status.line} />
      {status.broken.length + status.paused_sources.length > 0 ? <Broken status={status} /> : null}
    </>
  );
}

function Nothing({ line }: { line: number }) {
  return (
    <Notice title="There is nothing to measure yet">
      <Text>{`When the first cards are there, some are drawn at random for you to check. From your answers comes the share that is right; below ${line} % a version of the instructions is stopped.`}</Text>
      <TextLink to={paths.review("samples")} label="Cards to check" />
    </Notice>
  );
}

function Full({ status }: { status: ImproveStatus }) {
  const { periods, line } = status;
  const skills = [...new Set(periods.map((period) => period.skill))];
  return (
    <>
      <Verdict status={status} />
      <Columns
        main={
          <>
            {skills.map((skill, index) => (
              <Precision key={skill} explain={index === 0} skill={skill} line={line} periods={periods.filter((period) => period.skill === skill)} />
            ))}
            <Versions status={status} />
          </>
        }
        side={
          <>
            <Minutes status={status} />
            <Broken status={status} />
            <Gates status={status} />
          </>
        }
      />
    </>
  );
}

/** The answers of a session count only while it agrees with the owner; then the page says whose they are. */
const whoChecked = (periods: PrecisionPeriod[]) => (periods.every((period) => period.by_you === period.judged) ? "you" : "you and an agent");

/** One sentence that answers the screen's question before any chart. */
function Verdict({ status }: { status: ImproveStatus }) {
  const cards = status.periods.filter((period) => period.skill === "fsh-cards").slice(-5);
  if (cards.length === 0) {
    return <Nothing line={status.line} />;
  }
  const judged = cards.reduce((sum, period) => sum + period.judged, 0);
  const right = cards.reduce((sum, period) => sum + period.right, 0);
  const inTime = status.minutes_per_100_cards <= status.minutes_limit;
  return (
    <Stack gap={1}>
      <Text variant="lead">
        {`${count(right)} of the last ${count(judged)} cards that ${whoChecked(cards)} checked were right. You spent ${status.minutes_per_100_cards} minutes on 100 new cards; ${inTime ? "the limit is" : "that is over the limit of"} ${status.minutes_limit}.`}
      </Text>
      <TextLink to={paths.review("samples")} label="Check more cards" />
    </Stack>
  );
}

function Precision({ skill, periods, line, explain }: { explain: boolean; skill: string; periods: PrecisionPeriod[]; line: number }) {
  const versions = [...new Set(periods.map((period) => period.version))];
  const shown = periods.slice(-12);
  return (
    <Section title={skillName(skill)} note={`how many of the checked ones were right; must not fall below ${line} %`}>
      <Intervals
        label={`${skillName(skill)}: the share that was right, by month`}
        line={line}
        from={shown.some((period) => period.low < 40) ? 0 : 40}
        points={shown.map((period) => ({
          key: `${period.version} ${period.from}`,
          label: `${monthName(period.from.slice(0, 7))}${versions.length > 1 ? `, version ${versions.indexOf(period.version) + 1}` : ""}`,
          value: (100 * period.right) / period.judged,
          low: period.low,
          high: period.high,
          detail: `${period.right} of ${period.judged}`,
        }))}
      />
      {explain ? (
        <Text variant="small" tone="muted">
          {`The dot is what ${whoChecked(periods)} found; the bar is where the true share lies with 95 % certainty. A version is stopped only when even the best end of the bar over its last 100 checks is below the line.`}
        </Text>
      ) : null}
      <Disclosure label="The same as a table">
        <Table
          label={`${skillName(skill)} by month`}
          columns={[{ label: "Period" }, { label: "Version", tight: true }, { label: "Right", number: true }, { label: "Checked", number: true }, { label: "Between", number: true }]}
          rows={periods.map((period) => ({
            id: `${period.version} ${period.from}`,
            cells: [`${day(period.from)} to ${day(period.to)}`, period.version.slice(0, 7), count(period.right), count(period.judged), `${period.low} and ${period.high} %`],
          }))}
        />
      </Disclosure>
    </Section>
  );
}

const STATES = { draft: "Draft", active: "In use", frozen: "Stopped", retired: "Retired" } as const;

function Versions({ status }: { status: ImproveStatus }) {
  return (
    <Section title="Versions of the instructions">
      <Table
        label="Versions of the instructions"
        columns={[{ label: "For" }, { label: "Version", tight: true }, { label: "State" }, { label: "Cards", number: true }]}
        rows={status.versions.map((version) => ({
          id: `${version.skill} ${version.version}`,
          cells: [
            <Text key="skill" weight="bold">
              {skillName(version.skill)}
            </Text>,
            version.version.slice(0, 7),
            <Stack key="state" gap={1} align="start">
              {version.state === "frozen" ? <Badge label="Stopped" tone="danger" /> : <Text>{STATES[version.state]}</Text>}
              <Text variant="small" tone="muted">{`since ${day(version.since)}${version.why ? `: ${version.why}` : ""}`}</Text>
            </Stack>,
            count(version.cards),
          ],
        }))}
      />
    </Section>
  );
}

function Minutes({ status }: { status: ImproveStatus }) {
  return (
    <Section title="Your minutes" note="spent on answers, by week">
      <WeekBars
        label="Your minutes by week"
        items={status.owner_minutes.map((week) => ({ key: week.week, label: day(week.week).replace(/ \d{4}$/, ""), value: week.minutes, text: `${week.minutes} min` }))}
      />
    </Section>
  );
}

function Broken({ status }: { status: ImproveStatus }) {
  const { broken, paused_sources: paused } = status;
  return (
    <Section title="Needs a repair">
      {broken.length === 0 ? <Text tone="muted">Nothing is broken.</Text> : null}
      <List label="Broken steps">
        {broken.map((one) => (
          <ListRow key={one.site} title={`Reading ${one.site}`} trailing={<Badge label="Broken" tone="danger" />}>
            <Text variant="small">{`Since ${day(one.since)}: ${one.what}.`}</Text>
          </ListRow>
        ))}
      </List>
      {paused.length > 0 ? (
        <Disclosure label={`Paused because nothing came of them (${paused.length})`} open={paused.length < 4}>
          <List label="Paused sources">
            {paused.map((source) => (
              <ListRow key={`${source.platform} ${source.title} ${source.since}`} title={source.title}>
                <Text variant="small" tone="muted">{`${source.platform} · ${some(source.contents, "text")} without a card · since ${day(source.since)}`}</Text>
              </ListRow>
            ))}
          </List>
        </Disclosure>
      ) : null}
    </Section>
  );
}

function Gates({ status }: { status: ImproveStatus }) {
  return (
    <Section title="Tests of new versions" note="a new one must repair a mistake and be no worse elsewhere">
      {status.gates.length === 0 ? <Text tone="muted">No changed version was tested yet.</Text> : null}
      <List label="Tests of new versions">
        {status.gates.map((gate) => (
          <ListRow key={`${gate.skill} ${gate.version}`} title={skillName(gate.skill)} trailing={<Badge label={gate.passed ? "Passed" : "Not passed"} tone="outline" />}>
            <Text variant="small">{`Worse in ${gate.losses}, better in ${gate.wins} of ${gate.cases} cases; the mistake solved ${gate.mistake.old} of ${gate.mistake.runs} times before, ${gate.mistake.new} of ${gate.mistake.runs} now`}</Text>
            <Text variant="small" tone="muted">{`${day(gate.at)} · version ${gate.version.slice(0, 7)}`}</Text>
          </ListRow>
        ))}
      </List>
      <Command note="Everything here in a terminal">fsh improve status</Command>
    </Section>
  );
}
