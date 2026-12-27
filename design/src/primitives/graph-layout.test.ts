import { largeGraph } from "../mocks/sets";
import { GAP, labels, next, place } from "./graph-layout";

const { nodes, edges } = largeGraph();
const many = nodes.map((node) => ({ id: node.id, group: 0 }));
const star = [..."abcde"].map((id) => ({ id, group: 0 }));
const rays = [..."bcde"].map((id) => ({ a: "a", b: id }));

describe("the picture of a graph", () => {
  it("has a place for every node, the same one each time, and none on another", () => {
    const placed = place(many, edges);
    expect(new Set(placed.map((node) => node.id)).size).toBe(500);
    expect(place(many, edges)).toEqual(placed);
    const distances = placed.flatMap((a, index) => placed.slice(index + 1).map((b) => Math.hypot(a.x - b.x, a.y - b.y)));
    const nearest = distances.reduce((least, one) => Math.min(least, one));
    expect(nearest).toBeGreaterThan(GAP * 0.45);
  });

  it("puts the first node in the middle and what touches it on a ring", () => {
    const placed = place(star, rays);
    expect(placed[0]).toEqual({ id: "a", x: 0, y: 0, ring: 0 });
    expect(placed.slice(1).every((node) => node.ring === 1 && Math.abs(Math.hypot(node.x, node.y) - 150) < 0.01)).toBe(true);
  });

  it("goes with an arrow key to the nearest node on that side, and back", () => {
    const placed = place(star, rays);
    const up = next(placed, "a", 0, -1);
    expect(up).toBe("b");
    expect(next(placed, "b", 0, 1)).toBe("a");
    expect(next(placed, "b", 0, -1)).toBeUndefined();
  });

  it("reaches every node with the arrow keys", () => {
    const placed = place(many, edges);
    const seen = new Set(["term:breakout"]);
    const open = ["term:breakout"];
    for (let id = open.pop(); id !== undefined; id = open.pop()) {
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]] as const) {
        const to = next(placed, id, dx, dy);
        if (to !== undefined && !seen.has(to)) {
          seen.add(to);
          open.push(to);
        }
      }
    }
    expect(seen.size).toBe(500);
  });

  it("names every node of a small graph, beside its mark and not on it", () => {
    const few = Array.from({ length: 16 }, (_, index) => ({ id: `n${index}`, group: 0 }));
    const placed = place(few, few.slice(1).map((node) => ({ a: "n0", b: node.id })));
    const half = 355 / 1.4;
    const shown = labels(placed, new Map(few.map((node) => [node.id, `the longer name of ${node.id}`])), ["n0"], 1 / 1.4, { left: -half, right: half, top: -half, bottom: half });
    expect(shown).toHaveLength(16);
    for (const one of shown) {
      const node = placed.find((each) => each.id === one.id);
      expect(Math.hypot(one.x - (node?.x ?? 0), one.y - (node?.y ?? 0))).toBeGreaterThan(7);
    }
  });

  it("names the selected node always, and lets no name leave the picture", () => {
    const placed = place(many, edges);
    const seen = { left: -900, right: 900, top: -900, bottom: 900 };
    const shown = labels(placed, new Map(nodes.map((node) => [node.id, node.label])), ["card:1000", "term:breakout"], 1, seen);
    expect(shown.map((one) => one.id)).toEqual(expect.arrayContaining(["card:1000", "term:breakout"]));
    for (const one of shown) {
      const wide = one.text.length * 14 * 0.52;
      expect(one.anchor === "end" ? one.x - wide : one.x).toBeGreaterThanOrEqual(-900);
      expect(one.anchor === "start" ? one.x + wide : one.x).toBeLessThanOrEqual(900);
    }
  });
});
