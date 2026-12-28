import type { Hit, HitType, SearchResult } from "../../contract/fsh";
import {
  Balance,
  Button,
  Choice,
  Command,
  Disclosure,
  List,
  ListRow,
  Marked,
  Notice,
  Screen,
  SearchField,
  Section,
  SelectField,
  Skeleton,
  Stack,
  Text,
  TextLink,
} from "../../primitives";
import { EVIDENCE, capital, count, day, kindName, plain, shellWord, some } from "../format";
import { paths } from "../paths";
import { ProblemNotice, SlowNote } from "../shared";
import { filtersOn, noFilters, type Filters, type SearchEvent, type SearchState } from "./state";

export interface SearchViewProps {
  state: SearchState;
  helperRuns: boolean;
  dispatch: (event: SearchEvent) => void;
}

const TYPES: Record<HitType, string> = { cards: "Cards", persons: "People", contents: "Texts", skills: "Rulebooks" };
const EXAMPLES = ["sell part of a breakout", "size after losing trades", "volume on the breakout day", "bond yields and shares"];

/** Over all types; undefined while one of them is not counted. */
const countAll = (facets: SearchResult["facets"]) => {
  const counts = (Object.keys(TYPES) as HitType[]).map((type) => facets[type]);
  return counts.includes(undefined) ? undefined : counts.reduce<number>((sum, one) => sum + (one ?? 0), 0);
};

export function SearchView({ state, helperRuns, dispatch }: SearchViewProps) {
  const { answer, filters, text, busy, problem } = state;
  return (
    <Screen title="Search" quietTitle>
      <Stack gap={4}>
        <SearchField
          label="Search the store"
          size="large"
          placeholder="A question or a few words"
          value={text}
          onChange={(typed) => dispatch({ type: "typed", text: typed })}
          onEnter={() => dispatch({ type: "again" })}
          start
          slash
        />
        {answer ? (
          <Stack gap={3}>
            <Choice
              label="What to show"
              value={filters.type}
              onChange={(type) => dispatch({ type: "filtered", filters: { type } })}
              options={[
                { value: "all", label: "All", count: countAll(answer.result.facets) },
                ...(Object.keys(TYPES) as HitType[]).map((type) => ({ value: type, label: TYPES[type], count: answer.result.facets[type] })),
              ]}
            />
            <FilterFields filters={filters} onChange={(changed) => dispatch({ type: "filtered", filters: changed })} />
          </Stack>
        ) : null}
      </Stack>
      {problem ? (
        <ProblemNotice what="The answer" problem={problem} onRetry={() => dispatch({ type: "again" })} />
      ) : answer ? (
        <Answers state={state} helperRuns={helperRuns} dispatch={dispatch} />
      ) : text.trim() === "" ? (
        <Start helperRuns={helperRuns} />
      ) : (
        <Stack gap={4}>
          {busy === "slow" ? <SlowNote /> : null}
          <Skeleton label="Searching" rows={6} />
        </Stack>
      )}
    </Screen>
  );
}

function FilterFields({ filters, onChange }: { filters: Filters; onChange: (changed: Partial<Filters>) => void }) {
  const on = filtersOn(filters);
  const kinds = ["rule", "setup", "observation", "mechanism", "definition", "metric", "practice"] as const;
  const topics = ["setup_and_screening", "entry_and_execution", "trade_management", "risk_and_sizing", "psychology_and_review", "market_dynamics", "concept", "research_method"] as const;
  return (
    <Disclosure label={on === 0 ? "Narrow the cards" : `Narrow the cards (${on} on)`} open={on > 0}>
      <Stack gap={3}>
        <Stack direction="row" gap={3} align="end" wrap>
          <SelectField label="Kind" value={filters.kind} onChange={(kind) => onChange({ kind })} options={[{ value: "", label: "Any kind" }, ...kinds.map((kind) => ({ value: kind, label: kindName(kind) }))]} />
          <SelectField label="Topic" value={filters.category} onChange={(category) => onChange({ category })} options={[{ value: "", label: "Any topic" }, ...topics.map((topic) => ({ value: topic, label: capital(plain(topic)) }))]} />
          <SelectField
            label="Evidence, at least"
            value={filters.evidence}
            onChange={(evidence) => onChange({ evidence })}
            options={[{ value: "", label: "Any evidence" }, ...EVIDENCE.map(({ level }) => ({ value: level, label: capital(level) }))]}
          />
          <SelectField
            label="Said by, at least"
            value={filters.persons}
            onChange={(persons) => onChange({ persons })}
            options={[
              { value: "", label: "Anybody" },
              { value: "2", label: "2 people" },
              { value: "3", label: "3 people" },
            ]}
          />
        </Stack>
        {on > 0 ? <Button label="Clear these" variant="ghost" onPress={() => onChange({ ...noFilters, type: filters.type })} /> : null}
      </Stack>
    </Disclosure>
  );
}

function Answers({ state, helperRuns, dispatch }: SearchViewProps) {
  const { answer, busy, limit, filters } = state;
  if (!answer) {
    return null;
  }
  const { results, query, facets } = answer.result;
  const all = (filters.type === "all" ? countAll(facets) : facets[filters.type]) ?? results.length;
  if (results.length === 0) {
    return <NoHits query={query} narrowed={filtersOn(filters) > 0 || filters.type !== "all"} onClear={() => dispatch({ type: "filtered", filters: noFilters })} />;
  }
  const time = answer.elapsed >= 1000 ? `${(answer.elapsed / 1000).toFixed(1)} s` : `${answer.elapsed} ms`;
  return (
    <Section
      title={`${count(all)} ${all === 1 ? "answer" : "answers"}`}
      note={busy === "no" ? `for “${query}” in ${time}${helperRuns ? "" : "; without the helper process the search waits until you stop typing"}` : `for “${query}”, looking for the new words`}
    >
      {busy === "slow" ? <SlowNote /> : null}
      <List label="Answers">
        {results.map((hit) => (
          <HitRow key={`${hit.type} ${hit.id}`} hit={hit} />
        ))}
      </List>
      {all > results.length && results.length >= limit ? <Button label="Show more" variant="secondary" onPress={() => dispatch({ type: "more" })} /> : null}
    </Section>
  );
}

/** Said only when it surprises: none of the words is in the hit. */
const reason = ({ ranks }: Hit) => (Object.keys(ranks).every((index) => index === "vec") ? "found by its meaning, not by your words" : null);

function HitRow({ hit }: { hit: Hit }) {
  const { meta } = hit;
  const said = meta.who && meta.who.length > 0 ? meta.who.join(", ") : null;
  if (hit.type === "cards") {
    const facts = [meta.kind && kindName(meta.kind), meta.category && plain(meta.category), meta.evidence_level, said, reason(hit)].filter(Boolean).join(" · ");
    return (
      <ListRow title={hit.title} to={paths.card(Number(hit.id))} trailing={meta.support ? <Balance value={meta.support.value} /> : undefined}>
        <Marked lines={3}>{hit.snippet}</Marked>
        <Text variant="small" tone="muted">{facts}</Text>
      </ListRow>
    );
  }
  if (hit.type === "persons") {
    return (
      <ListRow title={hit.title} to={paths.person(hit.id)} trailing={<Text variant="small">{some(meta.cards ?? 0, "card")}</Text>}>
        <Marked lines={2}>{hit.snippet}</Marked>
        <Text variant="small" tone="muted">{["Person", plain(meta.profession ?? ""), meta.affiliation].filter(Boolean).join(" · ")}</Text>
      </ListRow>
    );
  }
  if (hit.type === "skills") {
    return (
      <ListRow title={hit.title} to={paths.person(meta.person_id ?? "")}>
        <Marked lines={2}>{hit.snippet}</Marked>
        <Text variant="small" tone="muted">Rulebook</Text>
      </ListRow>
    );
  }
  return (
    <ListRow title={hit.title} to={paths.graph(`content:${hit.id}`)}>
      <Marked lines={2} serif>
        {hit.snippet}
      </Marked>
      <Stack direction="row" gap={2} wrap>
        <Text variant="small" tone="muted">
          {[capital(plain(meta.content_type ?? "text")), meta.published_at ? day(meta.published_at) : null, said].filter(Boolean).join(" · ")}
        </Text>
        {hit.url ? <TextLink source={hit.url} label="Read it there" /> : null}
      </Stack>
    </ListRow>
  );
}

function Start({ helperRuns }: { helperRuns: boolean }) {
  return (
    <Section title="Ask in your own words" note={helperRuns ? "the answers come while you type" : "the answers come when you stop typing"}>
      <Text>It finds what means the same, not only the same words. English works best, because the cards are in English.</Text>
      <List label="Examples">
        {EXAMPLES.map((example) => (
          <ListRow key={example} title={example} to={paths.search(example)} />
        ))}
      </List>
    </Section>
  );
}

function NoHits({ query, narrowed, onClear }: { query: string; narrowed: boolean; onClear: () => void }) {
  return (
    <Notice title={`Nothing in the store answers “${query}”`} action={narrowed ? { label: "Search everything", onPress: onClear } : undefined}>
      <Text>{narrowed ? "A filter is on; without it there may be an answer." : "Try other words. If the question matters, store it: the agents then look for texts that answer it."}</Text>
      {narrowed ? null : <Command>{`fsh gap add --verdict no_answer --query${query.trimStart().startsWith("-") ? "=" : " "}${shellWord(query)}`}</Command>}
    </Notice>
  );
}
