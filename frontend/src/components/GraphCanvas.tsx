import { useMemo, useRef, useState, type PointerEvent, type WheelEvent } from 'react';
import type { GraphEdge, GraphNode } from '../api';

type Props = {
  nodes: GraphNode[];
  edges: GraphEdge[];
  selected: string | null;
  query: string;
  onSelect: (key: string) => void;
};

type Point = { x: number; y: number };
type Box = { x: number; y: number; w: number; h: number };

const WIDTH = 1000;
const HEIGHT = 700;
const ALWAYS_LABELLED = 20;

/**
 * A small force-directed layout, run once per graph: nodes push each other
 * apart, edges pull linked nodes together, and a weak pull keeps everything
 * near the centre. Deterministic, so the same graph always draws the same way.
 */
function layout(nodes: GraphNode[], edges: GraphEdge[]): Map<string, Point> {
  const n = nodes.length;
  const index = new Map(nodes.map((node, i) => [node.key, i]));
  const xs = new Float64Array(n);
  const ys = new Float64Array(n);
  nodes.forEach((_, i) => {
    // Golden-angle spiral: an even, repeatable starting spread.
    const angle = i * 2.399963;
    const radius = 18 * Math.sqrt(i + 1);
    xs[i] = Math.cos(angle) * radius;
    ys[i] = Math.sin(angle) * radius;
  });
  const links = edges
    .map((edge) => [index.get(edge.source_key), index.get(edge.target_key)] as const)
    .filter((pair): pair is readonly [number, number] => pair[0] !== undefined && pair[1] !== undefined);

  const iterations = 300;
  for (let step = 0; step < iterations; step++) {
    const cooling = 1 - step / iterations;
    const dx = new Float64Array(n);
    const dy = new Float64Array(n);
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        let rx = xs[i] - xs[j];
        let ry = ys[i] - ys[j];
        let dist2 = rx * rx + ry * ry;
        if (dist2 < 0.01) {
          rx = 0.1 * (i - j);
          ry = 0.1;
          dist2 = 0.02;
        }
        const force = 2600 / dist2;
        const dist = Math.sqrt(dist2);
        dx[i] += (rx / dist) * force;
        dy[i] += (ry / dist) * force;
        dx[j] -= (rx / dist) * force;
        dy[j] -= (ry / dist) * force;
      }
    }
    for (const [a, b] of links) {
      const rx = xs[b] - xs[a];
      const ry = ys[b] - ys[a];
      const dist = Math.sqrt(rx * rx + ry * ry) || 0.1;
      const force = (dist - 70) * 0.06;
      dx[a] += (rx / dist) * force;
      dy[a] += (ry / dist) * force;
      dx[b] -= (rx / dist) * force;
      dy[b] -= (ry / dist) * force;
    }
    for (let i = 0; i < n; i++) {
      dx[i] -= xs[i] * 0.012;
      dy[i] -= ys[i] * 0.012;
      const move = Math.sqrt(dx[i] * dx[i] + dy[i] * dy[i]);
      const cap = 30 * cooling + 0.5;
      const scale = move > cap ? cap / move : 1;
      xs[i] += dx[i] * scale;
      ys[i] += dy[i] * scale;
    }
  }

  // Fit the result into the drawing area.
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (let i = 0; i < n; i++) {
    minX = Math.min(minX, xs[i]);
    maxX = Math.max(maxX, xs[i]);
    minY = Math.min(minY, ys[i]);
    maxY = Math.max(maxY, ys[i]);
  }
  const pad = 60;
  const scale = Math.min((WIDTH - 2 * pad) / (maxX - minX || 1), (HEIGHT - 2 * pad) / (maxY - minY || 1), 4);
  const positions = new Map<string, Point>();
  nodes.forEach((node, i) => {
    positions.set(node.key, {
      x: WIDTH / 2 + (xs[i] - (minX + maxX) / 2) * scale,
      y: HEIGHT / 2 + (ys[i] - (minY + maxY) / 2) * scale,
    });
  });
  return positions;
}

function radius(node: GraphNode): number {
  return 7 + 3 * Math.sqrt(node.mention_count || 1);
}

export default function GraphCanvas({ nodes, edges, selected, query, onSelect }: Props) {
  const positions = useMemo(() => layout(nodes, edges), [nodes, edges]);
  const [view, setView] = useState<Box>({ x: 0, y: 0, w: WIDTH, h: HEIGHT });
  const [hovered, setHovered] = useState<string | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const drag = useRef<{ start: Point; view: Box } | null>(null);

  const focus = hovered ?? selected;
  const neighbours = useMemo(() => {
    const set = new Set<string>();
    if (!focus) return set;
    for (const edge of edges) {
      if (edge.source_key === focus) set.add(edge.target_key);
      if (edge.target_key === focus) set.add(edge.source_key);
    }
    return set;
  }, [edges, focus]);

  const needle = query.trim().toLowerCase();
  const matches = (node: GraphNode) => needle !== '' && node.name.toLowerCase().includes(needle);
  const labelled = new Set(
    [...nodes]
      .sort((a, b) => b.mention_count - a.mention_count)
      .slice(0, ALWAYS_LABELLED)
      .map((node) => node.key),
  );
  const zoomedIn = view.w < WIDTH * 0.6;

  function toSvg(clientX: number, clientY: number): Point {
    const rect = svgRef.current?.getBoundingClientRect();
    if (!rect) return { x: 0, y: 0 };
    return {
      x: view.x + ((clientX - rect.left) / rect.width) * view.w,
      y: view.y + ((clientY - rect.top) / rect.height) * view.h,
    };
  }

  function onWheel(event: WheelEvent<SVGSVGElement>) {
    const factor = event.deltaY > 0 ? 1.15 : 1 / 1.15;
    const point = toSvg(event.clientX, event.clientY);
    const w = Math.min(WIDTH * 3, Math.max(WIDTH / 8, view.w * factor));
    const h = (w / view.w) * view.h;
    setView({
      x: point.x - ((point.x - view.x) / view.w) * w,
      y: point.y - ((point.y - view.y) / view.h) * h,
      w,
      h,
    });
  }

  function onPointerDown(event: PointerEvent<SVGSVGElement>) {
    if ((event.target as Element).closest('.gnode')) return;
    drag.current = { start: { x: event.clientX, y: event.clientY }, view };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function onPointerMove(event: PointerEvent<SVGSVGElement>) {
    const current = drag.current;
    const rect = svgRef.current?.getBoundingClientRect();
    if (!current || !rect) return;
    const scale = current.view.w / rect.width;
    setView({
      ...current.view,
      x: current.view.x - (event.clientX - current.start.x) * scale,
      y: current.view.y - (event.clientY - current.start.y) * scale,
    });
  }

  function onPointerUp() {
    drag.current = null;
  }

  const dim = (key: string) => focus !== null && key !== focus && !neighbours.has(key);

  return (
    <div className="graph-canvas-wrap">
      <svg
        ref={svgRef}
        className="graph-canvas"
        viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
        onWheel={onWheel}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerLeave={onPointerUp}
        role="img"
        aria-label="Knowledge graph. Click a concept to see where the books discuss it."
      >
        <g>
          {edges.map((edge) => {
            const a = positions.get(edge.source_key);
            const b = positions.get(edge.target_key);
            if (!a || !b) return null;
            const active = focus !== null && (edge.source_key === focus || edge.target_key === focus);
            return (
              <line
                key={`${edge.source_key}|${edge.relationship}|${edge.target_key}`}
                x1={a.x}
                y1={a.y}
                x2={b.x}
                y2={b.y}
                className={active ? 'gedge active' : focus ? 'gedge faded' : 'gedge'}
              >
                <title>{`${edge.source} ${edge.relationship.toLowerCase().replace(/_/g, ' ')} ${edge.target}`}</title>
              </line>
            );
          })}
        </g>
        <g>
          {nodes.map((node) => {
            const point = positions.get(node.key);
            if (!point) return null;
            const r = radius(node);
            const classes = ['gnode'];
            if (node.key === selected) classes.push('selected');
            if (matches(node)) classes.push('match');
            if (dim(node.key)) classes.push('faded');
            const showLabel =
              zoomedIn || labelled.has(node.key) || node.key === focus || neighbours.has(node.key) || matches(node);
            return (
              <g
                key={node.key}
                className={classes.join(' ')}
                transform={`translate(${point.x} ${point.y})`}
                onClick={() => onSelect(node.key)}
                onPointerEnter={() => setHovered(node.key)}
                onPointerLeave={() => setHovered(null)}
                tabIndex={0}
                role="button"
                aria-label={`${node.name}, mentioned on ${node.mention_count} page${node.mention_count === 1 ? '' : 's'}`}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') onSelect(node.key);
                }}
              >
                <circle r={r} />
                {showLabel && (
                  <text y={-r - 4} textAnchor="middle">
                    {node.name}
                  </text>
                )}
              </g>
            );
          })}
        </g>
      </svg>
      <div className="graph-canvas-help">Scroll to zoom · drag to pan · click a concept</div>
      <button
        type="button"
        className="btn graph-reset"
        onClick={() => setView({ x: 0, y: 0, w: WIDTH, h: HEIGHT })}
      >
        Reset view
      </button>
    </div>
  );
}
