import type { AgentId } from "@/data/agents";
import type { StepState } from "@/features/process-flows/engine";
import type { FileState } from "@/data/files";
import { subscribeFrame } from "@/lib/frame";
import { isLive } from "@/lib/live";
import { prefersCalm } from "@/lib/media";
import { indexOf, nodes, route } from "./graph";
import { networkLayout, treeLayout, type Point, type Stage, type Tree } from "./layout";

// Draws the network. Points and lines are on the canvas, agents and labels are HTML on top of it,
// so they can be read, focused and clicked.

export type SceneFile = { id: string; at: number; state: FileState };
/** What stands on the route: one file, or all files of a stage when there are too many to show. */
type Mark = { id: string; files: SceneFile[]; state: FileState; step: number; way: number };

/** `flip` when there is no room on the right for the note. */
export type Hover = Point & { id: string; flip: boolean };

type Options = {
  canvas: HTMLCanvasElement;
  /** The agents and the tower, by their id. */
  labels: Map<string, HTMLElement>;
  measure: () => Stage;
};

const names = [
  "page",
  "ink",
  "dim",
  "cyan",
  "cyan-light",
  "on-cyan",
  "steel",
  "edge",
  "planned",
  "people-edge",
  "stop",
  "on-stop",
  "ok",
] as const;
type Colours = Record<(typeof names)[number], string>;

const MOVE = 0.95; // seconds
/** Up to this many files stand on the route one by one. More become one container with a number. */
const SINGLE_FILES = 3;
const FAINT = 0.1;
const ease = (t: number) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2);
const out = (t: number) => 1 - (1 - t) ** 3;
const unit = (value: number) => Math.min(1, Math.max(0, value));
const mix = (a: number, b: number, share: number) => a + (b - a) * share;

type Live = {
  // now, where it came from, where it goes
  x: number;
  y: number;
  fromX: number;
  fromY: number;
  toX: number;
  toY: number;
  alpha: number;
  toAlpha: number;
  /** When it appears in the opening, in seconds, and for how long it travels there. */
  starts: number;
  takes: number;
  depth: number;
};

/** The full opening is for the first visit. Coming back to Home plays it faster. */
let played = false;
export const hasPlayed = () => played;

export function startScene({ canvas, labels, measure }: Options) {
  const context = canvas.getContext("2d")!;
  const calm = prefersCalm();
  const pace = played ? 1.9 : 1;
  let stage = measure();
  let network = networkLayout(stage);
  let tree: { id: AgentId; layout: Tree } | null = null;
  let lit: Set<string> | null = null;
  let camera = { x: 0, y: 0, zoom: 1 };
  let colours = {} as Colours;
  let light = false;
  let family = "sans-serif";
  let bots = new Map<string, StepState>();
  let files: SceneFile[] = [];
  let marks: Mark[] = [];
  let hovered: string | null = null;
  let moved = 1; // 0 to 1, the way to the next view
  let bend = 0; // 0 is the network, 1 is the open tree
  let bendFrom = 0;
  let zoom = 1;
  let zoomFrom = 1;
  let age = calm ? 99 : 0; // seconds since the opening began
  let clock = 0; // stands still while monitoring is paused
  const pointer = { x: 0, y: 0, toX: 0, toY: 0 };

  // The opening: beams shoot out, agents light up, then flows, tasks and the route.
  const order = new Map<number, number>();
  const live: Live[] = nodes.map((node, index) => {
    const place = order.get(node.parent) ?? 0;
    order.set(node.parent, place + 1);
    return {
      x: 0,
      y: 0,
      fromX: 0,
      fromY: 0,
      toX: 0,
      toY: 0,
      alpha: 1,
      toAlpha: 1,
      starts: node.type === "agent" ? 0.45 + ((place * 5) % 13) * 0.05 : place * 0.045,
      takes: node.type === "agent" ? 0.7 : 0.42,
      depth: node.type === "agent" ? 1 : node.type === "flow" ? 1.25 : 1.5 + (index % 4) * 0.2,
    };
  });
  nodes.forEach((node, index) => {
    if (node.type !== "flow" && node.type !== "task") return;
    const parent = live[node.parent]!;
    live[index]!.starts += parent.starts + parent.takes * 0.85;
  });
  const routeStarts = 2.1;

  function readColours() {
    const style = getComputedStyle(canvas);
    colours = Object.fromEntries(
      names.map((name) => [name, style.getPropertyValue(`--color-${name}`).trim()]),
    ) as Colours;
    light = document.documentElement.dataset.theme === "light";
    family = style.fontFamily;
    // on white, a pale point would get lost
    if (light) colours.planned = `color-mix(in srgb, ${colours.planned} 60%, ${colours.cyan})`;
    glows.clear();
  }

  // Soft lights are drawn once and then copied, blur on every frame would be slow.
  const glows = new Map<string, HTMLCanvasElement>();
  function glow(colour: string, x: number, y: number, radius: number, alpha: number) {
    if (alpha <= 0.004) return;
    let picture = glows.get(colour);
    if (!picture) {
      picture = document.createElement("canvas");
      picture.width = picture.height = 128;
      const brush = picture.getContext("2d")!;
      const fade = brush.createRadialGradient(64, 64, 0, 64, 64, 64);
      fade.addColorStop(0, colour);
      fade.addColorStop(0.22, `color-mix(in srgb, ${colour} 42%, transparent)`);
      fade.addColorStop(0.55, `color-mix(in srgb, ${colour} 10%, transparent)`);
      fade.addColorStop(1, `color-mix(in srgb, ${colour} 0%, transparent)`);
      brush.fillStyle = fade;
      brush.fillRect(0, 0, 128, 128);
      glows.set(colour, picture);
    }
    context.globalAlpha = unit(alpha);
    context.drawImage(picture, x - radius, y - radius, radius * 2, radius * 2);
  }

  /** Sends everything to its place in the current view. */
  function aim(jump = false) {
    const middle = network.points[0]!;
    if (tree) {
      const own = network.points[indexOf.get(tree.id)!]!;
      const to = tree.layout.agent;
      camera = {
        zoom: 2.3,
        x: own.x - (to.x - middle.x) / 2.3,
        y: own.y - (to.y - middle.y) / 2.3,
      };
    } else if (!lit || camera.zoom === 1) {
      camera = { x: middle.x, y: middle.y, zoom: 1 };
    }
    const places = new Map<string, Point>();
    if (tree) {
      for (const card of tree.layout.cards) places.set(card.id, card);
      for (const row of tree.layout.rows) places.set(row.id, row);
    }
    live.forEach((item, index) => {
      const node = nodes[index]!;
      const point = places.get(node.id) ?? {
        x: middle.x + (network.points[index]!.x - camera.x) * camera.zoom,
        y: middle.y + (network.points[index]!.y - camera.y) * camera.zoom,
      };
      item.fromX = item.x;
      item.fromY = item.y;
      item.toX = point.x;
      item.toY = point.y;
      if (tree) item.toAlpha = node.agent === tree.id ? 1 : 0;
      else item.toAlpha = !lit || lit.has(node.id) ? 1 : FAINT;
      if (jump) Object.assign(item, { x: point.x, y: point.y, alpha: item.toAlpha });
    });
    bendFrom = bend;
    zoomFrom = zoom;
    moved = jump || calm ? 1 : 0;
    if (moved === 1) arrive();
  }
  function arrive() {
    bend = tree ? 1 : 0;
    zoom = camera.zoom;
    for (const item of live) {
      item.x = item.toX;
      item.y = item.toY;
      if (calm) item.alpha = item.toAlpha;
    }
  }

  function resize() {
    stage = measure();
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(stage.width * ratio);
    canvas.height = Math.round(stage.height * ratio);
    network = networkLayout(stage);
    placeFiles();
    if (tree) tree.layout = treeLayout(tree.id, stage);
    aim(true);
  }

  // ---------- Drawing ----------

  const shown: (Point & { grown: number; alpha: number })[] = nodes.map(() => ({
    x: 0,
    y: 0,
    grown: 0,
    alpha: 0,
  }));

  function place() {
    const flat = 1 - bend;
    live.forEach((item, index) => {
      const spot = shown[index]!;
      const parent = shown[nodes[index]!.parent];
      const grown = index === 0 ? unit(age / 0.5) : out(unit((age - item.starts) / item.takes));
      const x = item.x + pointer.x * item.depth * flat;
      const y = item.y + pointer.y * item.depth * flat;
      spot.grown = grown;
      spot.x = parent ? mix(parent.x, x, grown) : x;
      spot.y = parent ? mix(parent.y, y, grown) : y;
      spot.alpha = item.alpha;
    });
  }

  function line(width: number, colour: string, alpha: number) {
    context.globalAlpha = unit(alpha);
    context.strokeStyle = colour;
    context.lineWidth = width;
    context.stroke();
  }

  function drawTower() {
    const { x, y, grown, alpha } = shown[0]!;
    if (alpha < 0.01) return;
    const size = network.size * zoom;
    const flash = age < 1.6 ? Math.sin(unit(age / 1.6) * Math.PI) : 0;
    glow(
      colours.cyan,
      x,
      y,
      (120 + flash * 90) * size * grown,
      (light ? 0.2 : 0.34) * alpha + flash * 0.4,
    );
    // one mark for every task, the bright ones run by themselves
    const marks = nodes.filter((node) => node.type === "task");
    const turn = clock * 0.03;
    const inner = 34 * size * out(grown);
    marks.forEach((task, index) => {
      const angle = turn + (index / marks.length) * Math.PI * 2;
      const on = task.kind === "automated";
      const long = (on ? 9 : 5) * size;
      context.beginPath();
      context.moveTo(x + Math.cos(angle) * inner, y + Math.sin(angle) * inner);
      context.lineTo(x + Math.cos(angle) * (inner + long), y + Math.sin(angle) * (inner + long));
      line(on ? 1.8 : 1, on ? colours.cyan : colours.steel, alpha * grown * (on ? 1 : 0.75));
    });
    context.beginPath();
    context.arc(x, y, 28.5 * size * grown, 0, Math.PI * 2);
    line(1, colours.cyan, 0.45 * alpha);
    context.beginPath();
    context.arc(x, y, 23 * size * grown, 0, Math.PI * 2);
    context.fillStyle = colours.cyan;
    context.globalAlpha = alpha;
    context.fill();
  }

  /** A beam is wide at the tower and thin at the agent. Agents with bots have a bright one. */
  function drawBeam(index: number, strong: boolean, stopped: boolean) {
    const tower = shown[0]!;
    const agent = shown[index]!;
    const alpha = Math.min(tower.alpha, agent.alpha) * (1 - bend);
    if (alpha < 0.01 || !agent.grown) return;
    const dx = agent.x - tower.x;
    const dy = agent.y - tower.y;
    const long = Math.hypot(dx, dy) || 1;
    const begin = Math.min(long, 41 * network.size * zoom);
    const sx = tower.x + (dx / long) * begin;
    const sy = tower.y + (dy / long) * begin;
    if (strong) {
      const half = 2.1 * network.size * Math.sqrt(zoom);
      const nx = (-dy / long) * half;
      const ny = (dx / long) * half;
      const fade = context.createLinearGradient(sx, sy, agent.x, agent.y);
      fade.addColorStop(0, colours.cyan);
      fade.addColorStop(1, stopped ? colours.stop : colours.steel);
      context.beginPath();
      context.moveTo(sx + nx, sy + ny);
      context.lineTo(agent.x, agent.y);
      context.lineTo(sx - nx, sy - ny);
      context.closePath();
      context.fillStyle = fade;
      context.globalAlpha = alpha * (light ? 0.8 : 0.85);
      context.fill();
    } else {
      context.beginPath();
      context.moveTo(sx, sy);
      context.lineTo(agent.x, agent.y);
      line(1, colours.steel, alpha * 0.5);
    }
    if (agent.grown < 1)
      glow(colours["cyan-light"], agent.x, agent.y, 26, 1); // the bright tip in the opening
    else if (strong && !stopped && age > 3) {
      const way = (clock * 0.16 + index * 0.37) % 2.2; // now and then a light runs out to the agent
      if (way < 1) {
        const px = mix(sx, agent.x, way);
        const py = mix(sy, agent.y, way);
        glow(colours["cyan-light"], px, py, 10 * network.size, alpha * Math.sin(way * Math.PI));
      }
    }
  }

  /** Point on the bent line between two agents. */
  function onRoute(step: number, way: number, from: Point[] = shown): Point {
    const a = from[route[step]!]!;
    const b = from[route[step + 1]!]!;
    const tower = from[0]!;
    const middle = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
    const c = {
      x: middle.x + (middle.x - tower.x) * 0.16,
      y: middle.y + (middle.y - tower.y) * 0.16,
    };
    const rest = 1 - way;
    return {
      x: rest * rest * a.x + 2 * rest * way * c.x + way * way * b.x,
      y: rest * rest * a.y + 2 * rest * way * c.y + way * way * b.y,
    };
  }

  function drawRoute() {
    const visible = (1 - bend) * (lit ? 0.35 : 1);
    if (visible < 0.02) return;
    for (let step = 0; step < route.length - 1; step++) {
      const grown = unit((age - routeStarts - step * 0.09) / 0.3);
      if (!grown) break;
      context.beginPath();
      for (let part = 0; part <= 16; part++) {
        const point = onRoute(step, (part / 16) * grown);
        if (part) context.lineTo(point.x, point.y);
        else context.moveTo(point.x, point.y);
      }
      line(1.4, colours.cyan, 0.5 * visible);
    }
    if (age < 4) return;
    const way = (clock * 0.55) % (route.length + 5); // one light runs along the whole route
    const step = Math.floor(way);
    if (step < route.length - 1) {
      const { x, y } = onRoute(step, way - step);
      glow(colours["cyan-light"], x, y, 13 * network.size, visible);
    }
  }

  /** Files stand one after the other on the route, and never on a name. */
  function placeFiles() {
    marks = [];
    for (let at = 0; at < route.length; at++) {
      const here = files.filter((file) => file.at === at);
      if (!here.length) continue;
      const step = Math.min(at, route.length - 2);
      let way = 0.18;
      const add = (id: string, own: SceneFile[]) => {
        way += 0.14;
        const covered = () => {
          const { x, y } = onRoute(step, way, network.points);
          return network.names.some(
            (box) => x > box.left - 8 && x < box.right + 8 && y > box.top - 6 && y < box.bottom + 6,
          );
        };
        while (covered() && way < 0.8) way += 0.04;
        const state = (["stopped", "running"] as const).find((worst) =>
          own.some((file) => file.state === worst),
        );
        marks.push({ id, files: own, state: state ?? "waiting", step, way });
      };
      if (here.length > SINGLE_FILES) add(`stage-${at}`, here);
      else for (const file of here) add(`file-${file.id}`, [file]);
    }
  }

  const isLit = (mark: Mark) =>
    !lit || lit.has(mark.id) || mark.files.some((file) => lit!.has(`file-${file.id}`));

  /** A file is a small container on the route. A larger one with a number holds many. */
  function drawMark(mark: Mark) {
    const grown = out(unit((age - routeStarts - 0.4 - mark.step * 0.09) / 0.4));
    const alpha = (1 - bend) * grown * (isLit(mark) ? 1 : 0.15);
    if (alpha < 0.02) return;
    const { x, y } = onRoute(mark.step, mark.way);
    const many = mark.id.startsWith("stage-");
    const size = network.size * Math.sqrt(zoom) * (hovered === mark.id ? 1.2 : 1);
    const number = String(mark.files.length);
    const high = many ? Math.max(12, 13 * size) : 7 * size;
    const wide = many ? high * (0.95 + number.length * 0.6) : 15 * size;
    const colour =
      mark.state === "stopped"
        ? colours.stop
        : mark.state === "running"
          ? colours.cyan
          : colours.steel;
    const [left, top] = [x - wide / 2, y - high / 2];
    if (mark.state !== "waiting") glow(colour, x, y, wide * 1.15, 0.35 * alpha);
    context.globalAlpha = alpha;
    context.fillStyle = colours.page;
    context.beginPath();
    context.roundRect(left - 2, top - 2, wide + 4, high + 4, 4);
    context.fill();
    context.fillStyle = colour;
    context.beginPath();
    context.roundRect(left, top, wide, high, many ? 2.5 : 1.4);
    context.fill();
    if (many) {
      context.fillStyle = mark.state === "stopped" ? colours["on-stop"] : colours["on-cyan"];
      context.font = `700 ${high * 0.72}px ${family}`;
      context.textAlign = "center";
      context.textBaseline = "middle";
      context.fillText(number, x, y + high * 0.05);
      return;
    }
    context.beginPath();
    for (let rib = 1; rib < 5; rib++) {
      context.moveTo(left + (rib * wide) / 5, top + 1.5);
      context.lineTo(left + (rib * wide) / 5, top + high - 1.5);
    }
    line(1, colours.page, 0.45 * alpha);
  }

  function drawLink(index: number) {
    const node = nodes[index]!;
    const spot = shown[index]!;
    const parent = shown[node.parent]!;
    const alpha = Math.min(spot.alpha, parent.alpha);
    if (alpha < 0.01 || !spot.grown) return;
    let from = parent.x;
    if (bend && node.type === "task" && tree && !tree.layout.narrow) {
      from += (tree.layout.cards[0]?.width ?? 0) * bend; // the line leaves the card on its right side
    }
    if (bend && tree?.layout.narrow) return; // a list on phones needs no lines
    context.beginPath();
    context.moveTo(from, parent.y);
    const pull = (spot.x - from) * 0.5 * bend;
    context.bezierCurveTo(from + pull, parent.y, spot.x - pull, spot.y, spot.x, spot.y);
    const state = node.type === "task" ? bots.get(node.id) : undefined;
    const on = state === "running" || state === "stopped" || node.kind === "automated";
    const colour = state === "stopped" ? colours.stop : on ? colours.cyan : colours.steel;
    line(on ? 1.2 : 1, colour, alpha * mix(on ? 0.75 : 0.42, on ? 0.9 : 0.6, bend));
  }

  function drawPoint(index: number) {
    const node = nodes[index]!;
    const { x, y, alpha, grown } = shown[index]!;
    if (alpha < 0.01 || !grown) return;
    const size = network.size * mix(Math.sqrt(zoom), 1.25, bend);
    if (grown < 1) glow(colours["cyan-light"], x, y, 12 * size, alpha);
    if (node.type === "flow") {
      const own = alpha * (1 - bend); // in the tree the flow is a card
      if (own < 0.01) return;
      context.beginPath();
      context.arc(x, y, 3.4 * size * grown, 0, Math.PI * 2);
      context.fillStyle = colours.page;
      context.globalAlpha = own;
      context.fill();
      line(1.2, colours.edge, own);
      return;
    }
    const state = bots.get(node.id);
    const big = hovered === node.id ? 1.5 : 1;
    if (state) {
      const colour =
        state === "stopped"
          ? colours.stop
          : state === "running"
            ? colours.cyan
            : state === "done"
              ? colours.ok
              : colours.dim;
      const beat = state === "stopped" ? 0.5 + 0.5 * Math.sin(clock * 3.2) : 0.35;
      if (state !== "waiting")
        glow(colour, x, y, (state === "stopped" ? 26 : 18) * size, alpha * (0.3 + beat * 0.45));
      context.beginPath();
      context.arc(x, y, 3.4 * size * big * grown, 0, Math.PI * 2);
      context.globalAlpha = alpha;
      context.fillStyle = colour;
      context.fill();
      context.beginPath();
      if (state === "running") {
        const turn = clock * 2.4 + index;
        context.arc(x, y, 6.6 * size * big * grown, turn, turn + 4.2);
      } else context.arc(x, y, 6.6 * size * big * grown, 0, Math.PI * 2);
      line(1.2, colour, alpha * (state === "running" ? 1 : 0.6));
      return;
    }
    const radius = (node.kind === "automated" ? 3.4 : 2.7) * size * big * grown;
    if (node.kind === "automated") glow(colours.cyan, x, y, 20 * size, alpha * 0.7);
    context.beginPath();
    context.arc(x, y, radius, 0, Math.PI * 2);
    context.globalAlpha = alpha;
    if (node.kind === "people" || node.kind === "ending") {
      context.fillStyle = colours.page;
      context.fill();
      line(
        1.1,
        node.kind === "people" ? colours["people-edge"] : colours.dim,
        alpha * (node.kind === "people" ? 1 : 0.5),
      );
    } else {
      context.fillStyle = node.kind === "automated" ? colours.cyan : colours.planned;
      context.fill();
    }
  }

  function moveLabels() {
    for (const [id, element] of labels) {
      const index = indexOf.get(id)!;
      const { x, y, alpha, grown } = shown[index]!;
      const isOpen = tree?.id === id;
      const scale = isOpen
        ? mix(1, tree!.layout.narrow ? 0.8 : 2, bend)
        : index === 0
          ? zoom
          : mix(1, 1.15, unit(zoom - 1));
      const show = index === 0 ? grown : unit((grown - 0.86) / 0.14);
      const own = alpha * show;
      element.style.transform = `translate3d(${x}px, ${y}px, 0) scale(${scale * mix(0.6, 1, show)})`;
      element.style.opacity = String(own);
      element.style.visibility = own < 0.02 ? "hidden" : "visible";
    }
  }

  function draw() {
    const ratio = canvas.width / stage.width;
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.globalAlpha = 1;
    context.clearRect(0, 0, stage.width, stage.height);
    place();
    const states = new Map<string, { bots: boolean; stopped: boolean }>();
    for (const node of nodes) {
      if (!node.agent || !bots.has(node.id)) continue;
      const known = states.get(node.agent);
      states.set(node.agent, {
        bots: true,
        stopped: known?.stopped || bots.get(node.id) === "stopped",
      });
    }
    drawRoute();
    nodes.forEach((node, index) => {
      if (node.type === "flow" || node.type === "task") drawLink(index);
    });
    nodes.forEach((node, index) => {
      const state = states.get(node.id);
      if (node.type === "agent") drawBeam(index, Boolean(state), Boolean(state?.stopped));
    });
    nodes.forEach((node, index) => {
      if (node.type === "flow" || node.type === "task") drawPoint(index);
    });
    marks.forEach(drawMark);
    drawTower();
    // a short flash when an agent lights up
    live.forEach((item, index) => {
      if (nodes[index]!.type !== "agent") return;
      const since = age - item.starts - item.takes * 0.8;
      if (since > 0 && since < 0.7) {
        glow(
          colours["cyan-light"],
          shown[index]!.x,
          shown[index]!.y,
          58 * network.size,
          0.9 * (1 - since / 0.7),
        );
      }
    });
    moveLabels();
  }

  const stop = subscribeFrame((_, delta) => {
    const intro = document.documentElement.dataset.intro;
    if (intro === "hold" || intro === "move") return; // the opening of the app comes first
    age += delta * pace;
    if (age > 3) played = true;
    if (isLive() && !calm) clock += delta;
    if (moved < 1) {
      moved = Math.min(1, moved + delta / MOVE);
      const way = ease(moved);
      for (const item of live) {
        item.x = mix(item.fromX, item.toX, way);
        item.y = mix(item.fromY, item.toY, way);
      }
      bend = mix(bendFrom, tree ? 1 : 0, way);
      zoom = mix(zoomFrom, camera.zoom, way);
      if (moved === 1) arrive();
    }
    const quick = 1 - Math.exp(-delta * 7);
    for (const item of live) item.alpha += (item.toAlpha - item.alpha) * quick;
    pointer.x += (pointer.toX - pointer.x) * quick * 0.6;
    pointer.y += (pointer.toY - pointer.y) * quick * 0.6;
    draw();
  });

  readColours();
  resize();

  return {
    resize,
    readColours,
    setBots(next: Map<string, StepState>) {
      bots = next;
    },
    setFiles(next: SceneFile[]) {
      files = next;
      placeFiles();
    },
    /** Opens one agent, or goes back to the network. Returns where its labels belong. */
    open(id: AgentId | null) {
      stage = measure();
      tree = id && { id, layout: treeLayout(id, stage) };
      lit = null;
      camera.zoom = 1;
      aim();
      return tree && tree.layout;
    },
    /** Lights some nodes up and, with `fly`, goes closer to them. */
    show(ids: Set<string> | null, fly = false) {
      if (tree) tree = null;
      lit = ids;
      camera = { x: 0, y: 0, zoom: 1 };
      if (ids && fly) {
        const points = [...ids].flatMap((id) => {
          const index = indexOf.get(id);
          return index ? [network.points[index]!] : []; // without the tower
        });
        if (points.length) {
          const xs = points.map(({ x }) => x);
          const ys = points.map(({ y }) => y);
          const [left, right] = [Math.min(...xs), Math.max(...xs)];
          const [top, bottom] = [Math.min(...ys), Math.max(...ys)];
          const near = Math.min(
            1.9,
            (stage.width * 0.7) / (right - left + 90),
            (stage.floor * 0.5) / (bottom - top + 90),
          );
          if (near > 1.12) {
            // the answer covers the lower part, so aim a little above the middle
            const up = (stage.floor * 0.16) / near;
            camera = { x: (left + right) / 2, y: (top + bottom) / 2 + up, zoom: near };
          }
        }
      }
      aim();
    },
    point(x: number, y: number) {
      if (matchMedia("(hover: hover)").matches && !calm) {
        pointer.toX = (0.5 - x / stage.width) * 9;
        pointer.toY = (0.5 - y / stage.height) * 7;
      }
      let best: Hover | null = null;
      let least = 13;
      const test = (id: string, point: Point, alpha: number) => {
        if (alpha < 0.5) return;
        const distance = Math.hypot(point.x - x, point.y - y);
        if (distance < least) {
          least = distance;
          best = { id, x: point.x, y: point.y, flip: point.x > stage.width - 19 * stage.rem };
        }
      };
      if (!tree) {
        nodes.forEach((node, index) => {
          if (node.type === "task" || node.type === "flow")
            test(node.id, shown[index]!, shown[index]!.alpha);
        });
        for (const mark of marks) test(mark.id, onRoute(mark.step, mark.way), 1);
      }
      hovered = (best as Hover | null)?.id ?? null;
      return best as Hover | null;
    },
    dispose: stop,
  };
}

export type Scene = ReturnType<typeof startScene>;
