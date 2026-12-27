import type { Graph, GraphEdge, GraphNode, NodeType } from "../../contract/fsh";
import type { PictureEdge, PictureNode, Shape } from "../../primitives";
import { sideOf } from "../format";

// What the graph screen makes of the answer: which kinds are shown, what the picture gets, and the
// sentences for the list and the side panel.

export const LIMIT = 500;
export const KINDS: readonly { type: NodeType; one: string; many: string; shape: Shape }[] = [
  { type: "card", one: "card", many: "Cards", shape: "circle" },
  { type: "person", one: "person", many: "People", shape: "square" },
  { type: "term", one: "term", many: "Terms", shape: "diamond" },
  { type: "content", one: "text", many: "Texts", shape: "page" },
];
const kindOf = (type: NodeType) => KINDS.find((kind) => kind.type === type) ?? { type, one: type, many: type, shape: "circle" as Shape };

export const detailOf = (node: GraphNode) => `${kindOf(node.type).one}${node.value === null ? "" : `, support ${node.value}`}`;
export const shapeOf = (type: NodeType) => kindOf(type).shape;

/** The graph without the kinds that are switched off; the node in the middle always stays. */
export function visible(graph: Graph, kinds: readonly NodeType[]): { nodes: GraphNode[]; edges: GraphEdge[] } {
  const nodes = graph.nodes.filter((node, index) => index === 0 || kinds.includes(node.type));
  const ids = new Set(nodes.map((node) => node.id));
  return { nodes, edges: graph.edges.filter((edge) => ids.has(edge.a) && ids.has(edge.b)) };
}

export function picture(nodes: readonly GraphNode[], edges: readonly GraphEdge[]): { nodes: PictureNode[]; edges: PictureEdge[] } {
  return {
    nodes: nodes.map((node) => ({
      id: node.id,
      label: node.label,
      detail: detailOf(node),
      shape: shapeOf(node.type),
      side: sideOf(node.value),
      group: KINDS.findIndex((kind) => kind.type === node.type),
    })),
    edges: edges.map((edge) => ({
      a: edge.a,
      b: edge.b,
      side: edge.kind === "agrees" ? "for" : edge.kind === "disagrees" || edge.kind === "contradicts" ? "against" : "none",
    })),
  };
}

const VERBS: Record<GraphEdge["kind"], [string, string]> = {
  said: ["says", "is said by"],
  from: ["comes from", "is the source of"],
  about: ["is about", "is the subject of"],
  owns: ["made", "was made by"],
  agrees: ["says the same as", "says the same as"],
  disagrees: ["says the opposite of", "says the opposite of"],
  related: ["is related to", "is related to"],
  contradicts: ["says the opposite of", "says the opposite of"],
  refines: ["is a closer version of", "is made more precise by"],
  prerequisite: ["is needed for", "needs"],
  example_of: ["is an example of", "has the example"],
};

export interface Tie {
  key: string;
  verb: string;
  other: GraphNode;
  n: number;
  since: string;
}

/** What touches a node, as sentences that start with it. */
export function ties(id: string, nodes: readonly GraphNode[], edges: readonly GraphEdge[]): Tie[] {
  const byId = new Map(nodes.map((node) => [node.id, node]));
  return edges.flatMap((edge) => {
    const here = edge.a === id ? 0 : edge.b === id ? 1 : undefined;
    const other = byId.get(here === 0 ? edge.b : edge.a);
    return here === undefined || !other ? [] : [{ key: `${edge.a} ${edge.b} ${edge.kind}`, verb: VERBS[edge.kind][here], other, n: edge.n, since: edge.since }];
  });
}

export function countLine(graph: Graph): string {
  const shown = graph.nodes.length.toLocaleString("en-US");
  if (graph.more) {
    return `${shown} of more than ${graph.total.toLocaleString("en-US")} nodes`;
  }
  return graph.cut ? `${shown} of ${graph.total.toLocaleString("en-US")} nodes` : `${shown} nodes`;
}

export type Period = "all" | "year" | "quarter";

/** The first day of a period that ends today; nothing for all time. */
export function since(period: Period, today: string): string | undefined {
  if (period === "all") {
    return undefined;
  }
  const from = new Date(`${today}T00:00:00Z`);
  from.setUTCMonth(from.getUTCMonth() - (period === "year" ? 12 : 3));
  return from.toISOString().slice(0, 10);
}
