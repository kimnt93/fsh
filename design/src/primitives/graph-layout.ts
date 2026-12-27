// Where the nodes of a graph stand: the node in question in the middle, what touches it on a ring
// around it, and what touches those behind them, in the direction of the node they hang on. The same
// graph always gets the same picture, and 500 nodes take no time (no simulation runs).

export interface Placed {
  id: string;
  x: number;
  y: number;
  /** 0 the middle, 1 one step away, 2 two steps. */
  ring: 0 | 1 | 2;
}

/** The least distance between two nodes, middle to middle. */
export const GAP = 26;
const FIRST_RING = 150;
const NEXT_RING = 92;

export function place(nodes: readonly { id: string; group: number }[], edges: readonly { a: string; b: string }[]): Placed[] {
  const root = nodes[0];
  if (!root) {
    return [];
  }
  const near = new Map<string, string[]>();
  const link = (from: string, to: string) => near.set(from, [...(near.get(from) ?? []), to]);
  for (const { a, b } of edges) {
    link(a, b);
    link(b, a);
  }
  const touching = new Set(near.get(root.id));
  const inner = nodes.filter((node) => node.id !== root.id && touching.has(node.id)).sort((a, b) => a.group - b.group);
  const isInner = new Set(inner.map((node) => node.id));
  const children = new Map<string, string[]>(inner.map((node) => [node.id, []]));
  const loose: string[] = [];
  for (const node of nodes) {
    if (node.id !== root.id && !isInner.has(node.id)) {
      const parent = (near.get(node.id) ?? []).find((id) => isInner.has(id));
      (parent === undefined ? loose : (children.get(parent) ?? loose)).push(node.id);
    }
  }
  const slots = [...children].map(([id, own]) => ({ id: id as string | null, own }));
  if (loose.length > 0) {
    slots.push({ id: null, own: loose });
  }
  // A node with many behind it gets more of the circle, by the root of their number.
  const shares = slots.map((slot) => 1 + Math.sqrt(slot.own.length) * 0.7);
  const all = shares.reduce((sum, share) => sum + share, 0);
  const smallest = (2 * Math.PI) / all;
  const first = Math.max(FIRST_RING, (GAP * 0.7) / smallest);
  const placed: Placed[] = [{ id: root.id, x: 0, y: 0, ring: 0 }];
  // Starts at the top and goes round with the clock.
  let angle = -Math.PI / 2;
  slots.forEach((slot, index) => {
    const wedge = ((shares[index] ?? 0) / all) * 2 * Math.PI;
    const middle = angle + (index === 0 ? 0 : wedge / 2);
    angle = index === 0 ? angle + wedge / 2 : angle + wedge;
    if (slot.id !== null) {
      placed.push({ id: slot.id, x: Math.cos(middle) * first, y: Math.sin(middle) * first, ring: 1 });
    }
    let row = 0;
    let rest = slot.own;
    while (rest.length > 0) {
      const radius = first + NEXT_RING + row * GAP;
      const step = GAP / radius;
      const fits = Math.max(1, Math.floor((wedge * 0.94) / step));
      const here = rest.slice(0, fits);
      const spread = Math.min(step * 1.6, here.length > 1 ? (wedge * 0.94) / here.length : step);
      here.forEach((id, place) => {
        const at = middle + (place - (here.length - 1) / 2) * spread;
        placed.push({ id, x: Math.cos(at) * radius, y: Math.sin(at) * radius, ring: 2 });
      });
      rest = rest.slice(fits);
      row += 1;
    }
  });
  return placed;
}

/** The nearest node in a direction, for the arrow keys. */
export function next(placed: readonly Placed[], from: string, dx: number, dy: number): string | undefined {
  const here = placed.find((node) => node.id === from);
  if (!here) {
    return placed[0]?.id;
  }
  let best: { id: string; cost: number } | undefined;
  for (const node of placed) {
    const [x, y] = [node.x - here.x, node.y - here.y];
    const along = x * dx + y * dy;
    const aside = Math.abs(x * dy - y * dx);
    if (node.id !== from && along > 1 && aside <= along * 1.2) {
      const cost = along + aside * 2;
      if (best === undefined || cost < best.cost) {
        best = { id: node.id, cost };
      }
    }
  }
  return best?.id;
}

export interface Box {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

const touch = (a: Box, b: Box) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

export interface Label {
  id: string;
  text: string;
  x: number;
  y: number;
  anchor: "start" | "middle" | "end";
}

/** The names that fit: those in `first` always, the others beside their node where they cover nothing
 * and at least a few letters of them stay inside the picture. */
export function labels(
  placed: readonly Placed[],
  names: ReadonlyMap<string, string>,
  first: readonly string[],
  unit: number,
  /** What of the graph is in the picture now. */
  seen: Box,
  /** How much larger than its own size a node is drawn. */
  grow = 1,
): Label[] {
  const size = 14 * unit;
  const alone = placed.every((node) => node.ring < 2);
  // From the middle of a node to its rim; a selected one has a circle around it.
  const rim = (node: Placed) => (first.includes(node.id) ? 13 : 7) * grow * (node.ring === 0 ? 1.7 : 1);
  const boxes: { id: string; box: Box }[] = placed.map((node) => {
    const half = 7 * grow * (node.ring === 0 ? 1.7 : 1);
    return { id: node.id, box: { left: node.x - half, right: node.x + half, top: node.y - half, bottom: node.y + half } };
  });
  const wanted = [...new Set([...first, ...placed.map((node) => node.id)])];
  const where = new Map(placed.map((node) => [node.id, node]));
  const out: Label[] = [];

  /** The name on one side of its node, or centred above or below it; nothing where it is too narrow. */
  const at = (node: Placed, full: string, anchor: Label["anchor"], above: boolean): { label: Label; box: Box } | undefined => {
    const reach = Math.max(11 * unit, rim(node) + 4 * unit);
    const [before, after] = [node.x - seen.left, seen.right - node.x];
    const room = anchor === "middle" ? 2 * Math.min(before, after) : (anchor === "start" ? after : before) - reach;
    const letters = Math.min(30, Math.floor(room / (size * 0.52)) - 1);
    if (letters < Math.min(10, full.length)) {
      return undefined;
    }
    const text = full.length > letters ? `${full.slice(0, letters - 1).trimEnd()}…` : full;
    const wide = text.length * size * 0.52 + 4 * unit;
    const x = anchor === "middle" ? node.x : node.x + (anchor === "start" ? reach : -reach);
    const y = anchor === "middle" ? node.y + (above ? -reach - size * 0.2 : reach + size * 0.9) : node.y + size * 0.35;
    const left = anchor === "middle" ? x - wide / 2 : anchor === "start" ? x : x - wide;
    return { label: { id: node.id, text, x, y, anchor }, box: { left, right: left + wide, top: y - size, bottom: y + size * 0.3 } };
  };

  for (const id of wanted) {
    const node = where.get(id);
    const full = names.get(id) ?? "";
    if (!node || full === "" || node.x < seen.left || node.x > seen.right || node.y < seen.top || node.y > seen.bottom) {
      continue;
    }
    const must = first.includes(id);
    // Above or below: away from what hangs on the node, so towards the middle when a second ring is there.
    const above = node.ring === 1 && !alone ? node.y > 0 : node.y < 0;
    const outwards = node.x > 0 ? "start" : "end";
    const inwards = node.x > 0 ? "end" : "start";
    const sides: Label["anchor"][] = node.ring === 0 ? ["middle"] : Math.abs(node.x) < 40 ? ["middle", ...(alone ? [outwards as Label["anchor"]] : [])] : [outwards, ...(alone ? ["middle" as const] : []), ...(must ? [inwards as Label["anchor"]] : [])];
    for (const side of sides) {
      const found = at(node, full, side, above);
      if (found && (must || boxes.every((other) => other.id === id || !touch(found.box, other.box)))) {
        boxes.push({ id: `label ${id}`, box: found.box });
        out.push(found.label);
        break;
      }
    }
  }
  return out;
}
