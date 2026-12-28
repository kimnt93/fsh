import { useMemo } from "react";
import type { Graph, GraphNode, NodeType } from "../../contract/fsh";
import {
  Balance,
  Button,
  Choice,
  Columns,
  GraphPicture,
  List,
  ListRow,
  NodeMark,
  Notice,
  Screen,
  Section,
  SelectField,
  Skeleton,
  Stack,
  Table,
  Text,
  TextLink,
  ToggleGroup,
} from "../../primitives";
import { capital, count, day, plain, sideOf, some } from "../format";
import type { Load } from "../load";
import { paths } from "../paths";
import { Loaded, ProblemNotice, SlowNote } from "../shared";
import { KINDS, countLine, detailOf, picture, shapeOf, ties, visible, type Period } from "./state";

export interface GraphControls {
  depth: "1" | "2";
  period: Period;
  kinds: NodeType[];
  view: "picture" | "list";
  /** Null: the node in the middle. */
  selected: string | null;
  /** Rows of the list on the screen. */
  rows: number;
}

export const ROWS = 100;
export const startControls: GraphControls = { depth: "1", period: "all", kinds: ["card", "person", "term", "content"], view: "picture", selected: null, rows: ROWS };

export interface GraphProps {
  node: string;
  load: Load<Graph>;
  onRetry: () => void;
  controls: GraphControls;
  onControls: (changed: Partial<GraphControls>) => void;
  onOpen: (to: string) => void;
}

/** Where a node leads: its own screen, or the graph around it. */
export function placeOf(id: string): string {
  const key = id.slice(id.indexOf(":") + 1);
  return id.startsWith("card:") ? paths.card(Number(key)) : id.startsWith("person:") ? paths.person(key) : paths.graph(id);
}

export function GraphView({ node, load, onRetry, controls, onControls, onOpen }: GraphProps) {
  const root = load.status === "ready" ? load.data.nodes[0] : undefined;
  if (load.status === "error" && load.problem.code === "NOT_FOUND") {
    return (
      <Screen title="Graph" back={{ label: "Start of the graph", to: paths.graph() }}>
        <Notice title="Nothing in the store has this address">
          <Text>Two cards or two records of a person may have been joined. Search for the name instead.</Text>
          <TextLink to={paths.search()} label="Search the store" />
        </Notice>
      </Screen>
    );
  }
  return (
    <Screen
      title={root ? root.label : "Graph"}
      kicker={root ? `Around this ${detailOf(root).split(",")[0] ?? "node"}` : undefined}
      aside={
        <Choice
          label="Show as"
          value={controls.view}
          onChange={(view) => onControls({ view })}
          options={[
            { value: "picture", label: "Picture" },
            { value: "list", label: "List" },
          ]}
        />
      }
    >
      <Stack gap={4}>
        <Controls graph={load.status === "ready" ? load.data : null} controls={controls} onControls={onControls} />
        {load.status === "ready" ? (
          <Body node={node} graph={load.data} controls={controls} onControls={onControls} onOpen={onOpen} />
        ) : load.status === "error" ? (
          <ProblemNotice what="The graph" problem={load.problem} onRetry={onRetry} />
        ) : (
          <Stack gap={3}>
            {load.slow ? <SlowNote /> : null}
            <Skeleton label="The graph is loading" rows={1} shape="block" />
          </Stack>
        )}
      </Stack>
    </Screen>
  );
}

function Controls({ graph, controls, onControls }: { graph: Graph | null; controls: GraphControls; onControls: GraphProps["onControls"] }) {
  const of = (type: NodeType) => graph?.nodes.filter((node, index) => index > 0 && node.type === type).length;
  return (
    <Stack direction="row" gap={4} align="end" wrap>
      <ToggleGroup
        label="Kinds of nodes"
        options={KINDS.map((kind) => ({ value: kind.type, label: kind.many, count: of(kind.type) }))}
        on={controls.kinds}
        onToggle={(type) => onControls({ kinds: controls.kinds.includes(type) ? controls.kinds.filter((one) => one !== type) : [...controls.kinds, type] })}
      />
      <Stack direction="row" gap={3} align="end">
        <SelectField
          label="How far"
          value={controls.depth}
          onChange={(depth) => onControls({ depth, selected: null })}
          options={[
            { value: "1", label: "One step" },
            { value: "2", label: "Two steps" },
          ]}
        />
        <SelectField
          label="Said in"
          value={controls.period}
          onChange={(period) => onControls({ period, selected: null })}
          options={[
            { value: "all", label: "All years" },
            { value: "year", label: "The last year" },
            { value: "quarter", label: "The last 3 months" },
          ]}
        />
      </Stack>
    </Stack>
  );
}

function Body({ graph, controls, onControls, onOpen }: Omit<GraphProps, "load" | "onRetry"> & { graph: Graph }) {
  const { nodes, edges } = useMemo(() => visible(graph, controls.kinds), [graph, controls.kinds]);
  const drawn = useMemo(() => picture(nodes, edges), [nodes, edges]);
  const root = nodes[0];
  const selected = nodes.find((node) => node.id === controls.selected) ?? root;
  if (!root || !selected) {
    return null;
  }
  const line = (
    <Text variant="small" tone="muted" announce>
      {`${countLine(graph)}${graph.cut ? ", those with the most quotes first" : ""}${nodes.length < graph.nodes.length ? `; ${count(nodes.length)} after your choice of kinds` : ""}`}
    </Text>
  );
  if (nodes.length === 1) {
    return (
      <Stack gap={3}>
        {line}
        <Notice title="Nothing else is linked here">
          <Text>With this choice of kinds and years the node stands alone. Show more kinds, or all years.</Text>
        </Notice>
      </Stack>
    );
  }
  if (controls.view === "list") {
    return (
      <Stack gap={3}>
        {line}
        <NodeTable nodes={nodes} edges={edges} rows={controls.rows} onMore={() => onControls({ rows: controls.rows + ROWS })} />
      </Stack>
    );
  }
  return (
    <Columns
      main={
        <Stack gap={3}>
          {line}
          <GraphPicture
            key={root.id}
            label={`The graph around ${root.label}. Arrow keys go from node to node, Enter opens one, plus and minus change the size.`}
            nodes={drawn.nodes}
            edges={drawn.edges}
            selected={selected.id}
            onSelect={(id) => onControls({ selected: id })}
            onOpen={(id) => onOpen(placeOf(id))}
          />
          <Legend />
        </Stack>
      }
      side={<Selected node={selected} root={root.id} nodes={nodes} edges={edges} />}
    />
  );
}

function Legend() {
  const marks = [
    { shape: "circle", side: "for", label: "Card, more for it" },
    { shape: "circle", side: "against", label: "Card, more against it" },
    { shape: "circle", side: "none", label: "Card in the middle" },
    { shape: "square", side: "none", label: "Person" },
    { shape: "diamond", side: "none", label: "Term" },
    { shape: "page", side: "none", label: "Text" },
  ] as const;
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={4} wrap>
        {marks.map((mark) => (
          <Stack key={mark.label} direction="row" gap={1} align="center">
            <NodeMark shape={mark.shape} side={mark.side} />
            <Text variant="small">{mark.label}</Text>
          </Stack>
        ))}
      </Stack>
      <Text variant="small" tone="muted">
        A blue line joins two people who say the same, a dashed orange one those who say the opposite. Drag to move, Ctrl and the wheel to zoom; with the keyboard: arrows, Enter, + and −.
      </Text>
    </Stack>
  );
}

function Selected({ node, root, nodes, edges }: { node: GraphNode; root: string; nodes: GraphNode[]; edges: Graph["edges"] }) {
  const all = ties(node.id, nodes, edges);
  const own = node.type === "card" ? "Open the card" : node.type === "person" ? "Open the person" : null;
  return (
    <Section title={node.type === "term" ? plain(node.label) : node.label} note={capital(detailOf(node))}>
      <Stack direction="row" gap={4} wrap>
        {own ? <TextLink to={placeOf(node.id)} label={own} weight="bold" /> : null}
        {node.id === root ? null : <TextLink to={paths.graph(node.id)} label="Put it in the middle" />}
      </Stack>
      <List label="What it touches">
        {all.slice(0, 10).map((tie) => (
          <ListRow key={tie.key} title={<Text>{tie.other.label}</Text>} trailing={tie.other.value === null ? undefined : <Balance value={tie.other.value} />}>
            <Text variant="small" tone="muted">{`${tie.verb}${tie.n > 1 ? `, ${tie.n} times` : ""}, since ${day(tie.since)}`}</Text>
          </ListRow>
        ))}
      </List>
      {all.length > 10 ? <Text variant="small" tone="muted">{`and ${count(all.length - 10)} more; the list has them all`}</Text> : null}
    </Section>
  );
}

function NodeTable({ nodes, edges, rows, onMore }: { nodes: GraphNode[]; edges: Graph["edges"]; rows: number; onMore: () => void }) {
  const byId = useMemo(() => new Map(nodes.map((node) => [node.id, ties(node.id, nodes, edges)])), [nodes, edges]);
  const rest = nodes.length - 1 - rows;
  return (
    <Stack gap={4}>
      <Table
        label="Nodes of the graph"
        columns={[{ label: "Name" }, { label: "Kind" }, { label: "Support" }, { label: "Touches" }]}
        rows={nodes.slice(1, rows + 1).map((node) => {
          const all = byId.get(node.id) ?? [];
          const first = all[0];
          return {
            id: node.id,
            cells: [
              <TextLink key="name" to={placeOf(node.id)} label={node.label} weight="bold" />,
              <Stack key="kind" direction="row" gap={1} align="center">
                <NodeMark shape={shapeOf(node.type)} side={sideOf(node.value)} />
                <Text>{capital(detailOf(node).split(",")[0] ?? "")}</Text>
              </Stack>,
              node.value === null ? null : <Balance key="support" value={node.value} />,
              first ? `${first.verb} ${first.other.label}${all.length > 1 ? `, and ${some(all.length - 1, "more", "more")}` : ""}` : null,
            ],
          };
        })}
      />
      {rest > 0 ? <Button label={`Show ${Math.min(ROWS, rest)} more`} variant="secondary" onPress={onMore} /> : null}
    </Stack>
  );
}

export interface GraphStartProps {
  load: Load<{ id: string; name: string; cards: number; work: string }[]>;
  onRetry: () => void;
}

/** Without a node: where to start. */
export function GraphStartView({ load, onRetry }: GraphStartProps) {
  return (
    <Screen title="Graph" lead="Who says what, who agrees, and what it rests on. It always starts from one card, person, term or text.">
      <Loaded what="The start of the graph" load={load} onRetry={onRetry}>
        {(rows) =>
          rows.length === 0 ? (
            <Notice title="There is nothing to draw yet">
              <Text>The graph grows from the cards. Read some texts first; the overview says how.</Text>
              <TextLink to={paths.overview} label="Go to the overview" />
            </Notice>
          ) : (
            <Section title="Start with a person" note="or open any card and choose “Show in the graph”">
              <List label="People with the most cards">
                {rows.map((row) => (
                  <ListRow key={row.id} title={row.name} to={paths.graph(`person:${row.id}`)} trailing={<Text variant="small">{some(row.cards, "card")}</Text>}>
                    <Text variant="small" tone="muted">
                      {row.work}
                    </Text>
                  </ListRow>
                ))}
              </List>
            </Section>
          )
        }
      </Loaded>
    </Screen>
  );
}
