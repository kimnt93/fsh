import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { Button } from "./controls";
import { labels, next, place } from "./graph-layout";
import css from "./graph.module.css";

export type Shape = "circle" | "square" | "diamond" | "page";
export type Side = "for" | "against" | "none";

export interface PictureNode {
  id: string;
  label: string;
  /** The kind of the node for a screen reader: "card, support 72". */
  detail: string;
  shape: Shape;
  /** The side that the evidence of a card is on; it colors the node. */
  side: Side;
  /** Nodes of one group stand beside each other. */
  group: number;
}

export interface PictureEdge {
  a: string;
  b: string;
  side: Side;
}

function Outline({ shape }: { shape: Shape }) {
  if (shape === "circle") {
    return <circle r="7" />;
  }
  if (shape === "square") {
    return <rect x="-6" y="-6" width="12" height="12" />;
  }
  if (shape === "diamond") {
    return <path d="M0-8 8 0 0 8-8 0Z" />;
  }
  return <path d="M-5.5-7H2L5.500-3.500V7H-5.500Z" />;
}

/** The sign of a kind of node, for a legend or beside a name. */
export function NodeMark({ shape, side = "none" }: { shape: Shape; side?: Side }) {
  return (
    <svg className={css.sign} viewBox="-10 -10 20 20" aria-hidden="true">
      <g className={css.shape} data-shape={shape} data-side={side}>
        <Outline shape={shape} />
      </g>
    </svg>
  );
}

const ARROWS: Record<string, [number, number]> = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] };

export interface GraphPictureProps {
  label: string;
  nodes: readonly PictureNode[];
  edges: readonly PictureEdge[];
  selected: string;
  onSelect: (id: string) => void;
  /** Enter or a double click on a node. */
  onOpen: (id: string) => void;
}

/** The picture of a graph: mouse, touch and keyboard. The same facts stand in the list beside it. */
export function GraphPicture({ label, nodes, edges, selected, onSelect, onOpen }: GraphPictureProps) {
  const box = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState({ width: 720, height: 560 });
  const [view, setView] = useState({ zoom: 1, x: 0, y: 0 });
  const [hover, setHover] = useState<string | null>(null);
  const drag = useRef<{ x: number; y: number; moved: boolean } | null>(null);

  useEffect(() => {
    const element = box.current;
    if (!element || typeof ResizeObserver === "undefined") {
      return undefined;
    }
    const observer = new ResizeObserver(() => setSize({ width: element.clientWidth, height: element.clientHeight }));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const placed = useMemo(() => place(nodes, edges), [nodes, edges]);
  const names = useMemo(() => new Map(nodes.map((node) => [node.id, node.label])), [nodes]);
  const byId = useMemo(() => new Map(nodes.map((node) => [node.id, node])), [nodes]);
  const where = useMemo(() => new Map(placed.map((node) => [node.id, node])), [placed]);

  // Room for names beside the outer nodes; on a phone many nodes need it more, and a touch names them.
  const reach = Math.max(...placed.map((node) => Math.hypot(node.x, node.y)), 60);
  const alone = placed.every((node) => node.ring < 2);
  const room = size.width < 500 && !alone ? 20 : Math.min(150, size.width * 0.17);
  const fit = Math.min((size.width / 2 - room) / reach, (size.height / 2 - (alone ? 48 : 28)) / reach, 1.4);
  const scale = Math.max(fit, 0.05) * view.zoom;
  const unit = 1 / scale;
  const focusOn = hover ?? selected;
  const neighbours = useMemo(
    () => new Set(edges.flatMap((edge) => (edge.a === focusOn ? [edge.b] : edge.b === focusOn ? [edge.a] : []))),
    [edges, focusOn],
  );
  const root = placed[0]?.id ?? "";
  // In a small picture the nodes shrink less than the ways between them.
  const grow = Math.min(1.6, Math.max(1, 0.75 * unit));
  const shown = useMemo(() => {
    const [halfX, halfY] = [size.width / 2, size.height / 2];
    const seen = { left: (-halfX - view.x) * unit, right: (halfX - view.x) * unit, top: (-halfY - view.y) * unit, bottom: (halfY - view.y) * unit };
    return labels(placed, names, [focusOn, root], unit, seen, grow);
  }, [placed, names, focusOn, root, unit, size, view.x, view.y, grow]);

  const zoomTo = (zoom: number) => {
    const to = Math.min(8, Math.max(1, zoom));
    setView((old) => (to === 1 ? { zoom: 1, x: 0, y: 0 } : { zoom: to, x: (old.x * to) / old.zoom, y: (old.y * to) / old.zoom }));
  };
  const zoomBy = (factor: number) => zoomTo(view.zoom * factor);

  const zoomRef = useRef(zoomBy);
  useEffect(() => {
    zoomRef.current = zoomBy;
  });
  useEffect(() => {
    // The wheel zooms with Ctrl (a pinch on a touchpad sends the same); alone it scrolls the page.
    const element = svg.current;
    const wheel = (event: WheelEvent) => {
      if (event.ctrlKey || event.metaKey) {
        event.preventDefault();
        zoomRef.current(event.deltaY < 0 ? 1.15 : 1 / 1.15);
      }
    };
    element?.addEventListener("wheel", wheel, { passive: false });
    return () => element?.removeEventListener("wheel", wheel);
  }, []);

  const keyOn = (event: KeyboardEvent, id: string) => {
    const arrow = ARROWS[event.key];
    if (arrow) {
      event.preventDefault();
      const to = next(placed, id, arrow[0], arrow[1]);
      const at = to === undefined ? undefined : where.get(to);
      if (to !== undefined && at) {
        onSelect(to);
        svg.current?.querySelector<SVGGElement>(`[data-node="${CSS.escape(to)}"]`)?.focus();
        // Bring a node that lies outside the picture into it.
        const [x, y] = [at.x * scale + view.x, at.y * scale + view.y];
        if (Math.abs(x) > size.width / 2 - 30 || Math.abs(y) > size.height / 2 - 30) {
          setView((old) => ({ ...old, x: -at.x * scale, y: -at.y * scale }));
        }
      }
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onOpen(id);
    } else if (event.key === "+" || event.key === "=") {
      zoomBy(1.4);
    } else if (event.key === "-") {
      zoomBy(1 / 1.4);
    } else if (event.key === "0") {
      zoomTo(1);
    }
  };

  const down = (event: PointerEvent) => {
    drag.current = { x: event.clientX, y: event.clientY, moved: false };
  };
  const move = (event: PointerEvent) => {
    const from = drag.current;
    if (!from || event.buttons === 0) {
      return;
    }
    const [dx, dy] = [event.clientX - from.x, event.clientY - from.y];
    if (from.moved || Math.hypot(dx, dy) > 4) {
      drag.current = { x: event.clientX, y: event.clientY, moved: true };
      setView((old) => ({ ...old, x: old.x + dx, y: old.y + dy }));
    }
  };

  const middle = `translate(${size.width / 2 + view.x} ${size.height / 2 + view.y}) scale(${scale})`;
  return (
    <div className={css.picture}>
      <div className={css.zoom} role="group" aria-label="Size of the picture">
        <Button label="Zoom in" variant="secondary" onPress={() => zoomBy(1.4)} disabled={view.zoom >= 8} />
        <Button label="Zoom out" variant="secondary" onPress={() => zoomBy(1 / 1.4)} disabled={view.zoom <= 1} />
        <Button label="Show all" variant="secondary" onPress={() => zoomTo(1)} disabled={view.zoom === 1 && view.x === 0 && view.y === 0} />
      </div>
      <div ref={box} className={css.box}>
        <svg
          ref={svg}
          className={css.svg}
          data-zoomed={view.zoom > 1 || undefined}
          width={size.width}
          height={size.height}
          role="group"
          aria-label={label}
          onPointerDown={down}
          onPointerMove={move}
        >
          <g transform={middle}>
            <g>
              {edges.map((edge) => {
                const [a, b] = [where.get(edge.a), where.get(edge.b)];
                const near = edge.a === focusOn || edge.b === focusOn;
                return a && b ? (
                  <line
                    key={`${edge.a} ${edge.b} ${edge.side}`}
                    className={css.edge}
                    data-side={edge.side}
                    data-near={near || undefined}
                    x1={a.x}
                    y1={a.y}
                    x2={b.x}
                    y2={b.y}
                  />
                ) : null;
              })}
            </g>
            {placed.map((at) => {
              const node = byId.get(at.id);
              return node ? (
                <g
                  key={at.id}
                  data-node={at.id}
                  className={css.node}
                  data-selected={at.id === selected || undefined}
                  data-near={at.id === focusOn || neighbours.has(at.id) || undefined}
                  transform={`translate(${at.x} ${at.y}) scale(${grow * (at.ring === 0 ? 1.7 : 1)})`}
                  role="button"
                  tabIndex={at.id === selected ? 0 : -1}
                  aria-label={`${node.label}, ${node.detail}`}
                  aria-pressed={at.id === selected}
                  onClick={() => {
                    if (!drag.current?.moved) {
                      onSelect(at.id);
                    }
                  }}
                  onDoubleClick={() => onOpen(at.id)}
                  onKeyDown={(event) => keyOn(event, at.id)}
                  onPointerEnter={() => setHover(at.id)}
                  onPointerLeave={() => setHover(null)}
                >
                  <circle r="13" className={css.reach} />
                  <g className={css.shape} data-shape={node.shape} data-side={node.side}>
                    <Outline shape={node.shape} />
                  </g>
                </g>
              ) : null;
            })}
            <g aria-hidden="true">
              {shown.map((one) => (
                <text
                  key={one.id}
                  className={css.name}
                  data-strong={one.id === focusOn || one.id === root || undefined}
                  x={one.x}
                  y={one.y}
                  textAnchor={one.anchor}
                  fontSize={14 * unit}
                  strokeWidth={(one.id === focusOn ? 7 : 4) * unit}
                >
                  {one.text}
                </text>
              ))}
            </g>
          </g>
        </svg>
      </div>
    </div>
  );
}
