import type { AgentId } from "@/data/agents";
import { indexOf, nodes } from "./graph";

// Where everything stands, in pixels of the stage.

export type Point = { x: number; y: number };
export type Box = { left: number; top: number; right: number; bottom: number };
export type Stage = {
  width: number;
  height: number;
  /** Pixels in 1rem. */
  rem: number;
  /** The heading and the question bar. The network keeps clear of them. */
  taken: Box[];
  /** Bottom of the part that is free for the network. */
  floor: number;
};

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

/** Pushes a point out of a box, over the nearest side. */
function pushOut(point: Point, box: Box, gap: number) {
  const left = point.x - (box.left - gap);
  const right = box.right + gap - point.x;
  const top = point.y - (box.top - gap);
  const bottom = box.bottom + gap - point.y;
  if (left <= 0 || right <= 0 || top <= 0 || bottom <= 0) return;
  const least = Math.min(left, right, top, bottom);
  if (least === bottom) point.y += bottom;
  else if (least === right) point.x += right;
  else if (least === top) point.y -= top;
  else point.x -= left;
}

/** Pushes a point out of the oval around a box, so points go round a name instead of lining up. */
function pushAround(point: Point, box: Box) {
  const middle = { x: (box.left + box.right) / 2, y: (box.top + box.bottom) / 2 };
  const dx = (point.x - middle.x) / ((box.right - box.left) * 0.66);
  const dy = (point.y - middle.y) / ((box.bottom - box.top) * 0.62);
  const distance = Math.hypot(dx, dy) || 0.01;
  if (distance >= 1) return;
  point.x = middle.x + (point.x - middle.x) / distance;
  point.y = middle.y + (point.y - middle.y) / distance;
}

export const isNarrow = (stage: Stage) => stage.width < 44 * stage.rem;

export type Network = {
  points: Point[];
  /** The space of every agent with its name. */
  names: Box[];
  size: number;
};

/** The whole network. The same size of screen always gives the same picture. */
export function networkLayout(stage: Stage): Network {
  const { width, height, rem, taken, floor } = stage;
  const narrow = isNarrow(stage);
  const ceiling = narrow
    ? Math.max(...taken.map((box) => (box.top < height / 3 ? box.bottom : 0)))
    : 0;
  const size = clamp(Math.min(width / 1000, (floor - ceiling) / 560), 0.62, 1.7);
  const middle = {
    x: width * (narrow ? 0.5 : 0.53),
    y: ceiling + (floor - ceiling) * (narrow ? 0.48 : 0.5),
  };
  const edge = {
    x: narrow ? 2.6 * rem : 4.6 * rem,
    top: 2.2 * rem,
    bottom: (narrow ? 4 : 4.4) * rem,
  };
  const reach = {
    x: Math.min(middle.x, width - middle.x) - edge.x,
    y: (floor - ceiling) / 2 - (narrow ? 1.6 : 1.9) * rem,
  };
  const points: Point[] = nodes.map(() => ({ ...middle }));
  const agentIndexes = nodes.flatMap((node, index) => (node.type === "agent" ? [index] : []));

  // 1. The agents stand on an oval, every other one a little further in.
  agentIndexes.forEach((index, turn) => {
    const angle = -2.5 + (turn / agentIndexes.length) * Math.PI * 2;
    const far = turn % 2 ? 0.7 : 1;
    points[index] = {
      x: middle.x + Math.cos(angle) * reach.x * far,
      y: middle.y + Math.sin(angle) * reach.y * far,
    };
  });
  const apart = { x: (narrow ? 5.9 : 9) * rem, y: (narrow ? 6 : 6.4) * rem };
  for (let round = 0; round < 120; round++) {
    for (const a of agentIndexes) {
      const own = points[a]!;
      for (const b of [0, ...agentIndexes]) {
        if (a === b) continue;
        const other = points[b]!;
        const dx = (own.x - other.x) / apart.x;
        const dy = (own.y - other.y) / apart.y;
        const distance = Math.hypot(dx, dy) || 0.01;
        if (distance >= 1) continue;
        const push = ((1 - distance) / distance) * 0.25;
        own.x += dx * apart.x * push;
        own.y += dy * apart.y * push;
      }
      for (const box of taken) pushOut(own, box, 2.4 * rem);
      own.x = clamp(own.x, edge.x, width - edge.x);
      own.y = clamp(own.y, ceiling + edge.top, floor - edge.bottom);
    }
  }

  // 2. The flows open away from the tower, and the tasks away from their flow.
  const wishes: Point[] = points.map((point) => ({ ...point }));
  const children = (parent: number) =>
    nodes.flatMap((node, index) => (node.parent === parent ? [index] : []));
  for (const agent of agentIndexes) {
    const center = points[agent]!;
    const out = Math.atan2(center.y - middle.y, center.x - middle.x);
    const flows = children(agent);
    flows.forEach((flow, turn) => {
      const spread = flows.length > 1 ? turn / (flows.length - 1) - 0.5 : 0;
      const angle = out + spread * 4.1;
      const far = (turn % 2 ? 50 : 42) * size;
      wishes[flow] = {
        x: center.x + Math.cos(angle) * far * 1.25,
        y: center.y + Math.sin(angle) * far,
      };
      const own = children(flow);
      own.forEach((task, place) => {
        const wide = own.length > 1 ? place / (own.length - 1) - 0.5 : 0;
        const turnBy = angle + wide * Math.min(3.4, own.length * 0.8);
        const long = (place % 2 ? 31 : 24) * size;
        wishes[task] = {
          x: wishes[flow]!.x + Math.cos(turnBy) * long,
          y: wishes[flow]!.y + Math.sin(turnBy) * long,
        };
      });
    });
  }

  // 3. Points that are too close move apart, until everything has room.
  const small = nodes.flatMap((node, index) =>
    node.type === "flow" || node.type === "task" ? [index] : [],
  );
  for (const index of small) points[index] = { ...wishes[index]! };
  const gap = 13.5 * size;
  const names: Box[] = agentIndexes.map((index) => {
    const { x, y } = points[index]!;
    const half = (narrow ? 2.6 : 1 + nodes[index]!.name.length * 0.25) * rem;
    return {
      left: x - half,
      right: x + half,
      top: y - 1.35 * rem,
      bottom: y + (narrow ? 3.4 : 4) * rem,
    };
  });
  for (let round = 0; round < 170; round++) {
    for (const a of small) {
      const own = points[a]!;
      own.x += (wishes[a]!.x - own.x) * 0.04;
      own.y += (wishes[a]!.y - own.y) * 0.04;
      for (const b of small) {
        if (b === a) continue;
        const other = points[b]!;
        const dx = own.x - other.x;
        const dy = own.y - other.y;
        const distance = Math.hypot(dx, dy) || 0.01;
        if (distance >= gap) continue;
        const push = ((gap - distance) / distance) * 0.35;
        own.x += dx * push;
        own.y += dy * push;
      }
      const fromTower = Math.hypot(own.x - middle.x, own.y - middle.y) || 1;
      const keep = 74 * size;
      if (fromTower < keep) {
        own.x = middle.x + ((own.x - middle.x) / fromTower) * keep;
        own.y = middle.y + ((own.y - middle.y) / fromTower) * keep;
      }
      for (const box of names) pushAround(own, box);
      for (const box of taken) pushOut(own, box, 10);
      own.x = clamp(own.x, 10, width - 10);
      own.y = clamp(own.y, ceiling + 10, floor - 8);
    }
  }
  return { points, names, size };
}

export type TreeCard = Point & { id: string; width: number; height: number };
export type TreeRow = Point & { id: string };
export type Tree = { agent: Point; cards: TreeCard[]; rows: TreeRow[]; narrow: boolean };

/** One agent, opened: the agent, its flows, and their tasks. */
export function treeLayout(agent: AgentId, stage: Stage): Tree {
  const { width, height, rem, taken, floor } = stage;
  const narrow = width < 56 * rem; // a list from here down
  const flows = nodes.filter((node) => node.type === "flow" && node.agent === agent);
  const tasksOf = (flow: string) => nodes.filter((node) => node.parent === indexOf.get(flow));
  const cards: TreeCard[] = [];
  const rows: TreeRow[] = [];
  const top = Math.max(0, ...taken.map((box) => (box.top < height / 3 ? box.bottom : 0)));

  if (narrow) {
    // one list, the tasks under their flow
    const count =
      flows.length * 1.15 + nodes.filter((n) => n.type === "task" && n.agent === agent).length;
    const step = Math.min(2.7 * rem, (floor - top - 1.5 * rem) / count);
    let y = top + 1.6 * rem;
    for (const flow of flows) {
      cards.push({ id: flow.id, x: 2.6 * rem, y, width: width - 4 * rem, height: step });
      y += step;
      for (const task of tasksOf(flow.id)) {
        rows.push({ id: task.id, x: 3.9 * rem, y });
        y += step;
      }
      y += step * 0.15;
    }
    return { agent: { x: 1.3 * rem, y: top + 1.6 * rem }, cards, rows, narrow };
  }

  const heights = flows.map((flow) => Math.max(3.9, tasksOf(flow.id).length * 2.55 + 0.7));
  const total = heights.reduce((sum, value) => sum + value, 0);
  const free = floor - 2.5 * rem;
  const shrink = Math.min(1, free / (total * rem));
  const start = 1.5 * rem + (free - total * rem * shrink) / 2;
  const cardWidth = clamp(width * 0.2, 12 * rem, 17 * rem);
  const cardLeft = width * 0.375;
  const rowLeft = cardLeft + cardWidth + clamp(width * 0.075, 3.5 * rem, 8 * rem);
  let y = start;
  flows.forEach((flow, index) => {
    const height = heights[index]! * rem * shrink;
    cards.push({
      id: flow.id,
      x: cardLeft,
      y: y + height / 2,
      width: cardWidth,
      height: Math.min(3.35 * rem, 3.35 * rem * shrink * 1.05),
    });
    const own = tasksOf(flow.id);
    own.forEach((task, place) => {
      const rowY = y + height / 2 + (place - (own.length - 1) / 2) * 2.55 * rem * shrink;
      const off = (rowY - (start + (total * rem * shrink) / 2)) / ((total * rem * shrink) / 2);
      rows.push({ id: task.id, x: rowLeft + 2.2 * rem * (1 - off * off), y: rowY });
    });
    y += height;
  });
  return {
    agent: { x: width * 0.19, y: start + (total * rem * shrink) / 2 + 2.2 * rem },
    cards,
    rows,
    narrow,
  };
}
