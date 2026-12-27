import type { Theme } from "@/lib/theme-key";

// The moon and the sun of the theme switch, made of dots on a grid of 9 x 9.
// # is a dot, + is a faint one.

const pictures: Record<Theme, string[]> = {
  dark: [
    "..###....",
    ".###...#.",
    "###.+....",
    "###+.+...",
    "###.+.+..",
    "####+.+.#",
    ".########",
    "..######.",
    "...###...",
  ],
  light: [
    "....#....",
    ".#.....#.",
    "...###...",
    "..#####..",
    "#.#####.#",
    "..#####..",
    "...###...",
    ".#.....#.",
    "....#....",
  ],
};
const ink: Record<Theme, [number, number, number]> = {
  dark: [236, 243, 248],
  light: [11, 26, 74],
};

const GRID = 9;
const MIDDLE = (GRID - 1) / 2;
const TIME = 620; // milliseconds
const TURN = [170, 330]; // when the ink changes colour, together with the key in globals.css
const SPREAD = 2.9; // how far the dots fly, in cells

type Dot = { x: number; y: number; alpha: number };

const dotsOf = (theme: Theme): Dot[] =>
  pictures[theme].flatMap((row, y) =>
    [...row].flatMap((mark, x) => (mark === "." ? [] : [{ x, y, alpha: mark === "#" ? 1 : 0.32 }])),
  );

/** Clears the canvas and returns a function that puts a dot on it. */
function prepare(canvas: HTMLCanvasElement, [red, green, blue]: number[]) {
  const context = canvas.getContext("2d");
  const side = Math.round(canvas.clientWidth * (window.devicePixelRatio || 1));
  if (!context || !side) return null;
  if (canvas.width !== side)
    canvas.width = canvas.height = side; // this clears it as well
  else context.clearRect(0, 0, side, side);

  // whole screen pixels, so the dots stay sharp however small the switch is
  const cell = Math.max(2, Math.round(side / 13));
  const dot = cell - Math.max(1, Math.round(cell * 0.24));
  const start = Math.round((side - cell * GRID + (cell - dot)) / 2);
  context.fillStyle = `rgb(${red} ${green} ${blue})`;
  return ({ x, y, alpha }: Dot) => {
    context.globalAlpha = Math.max(0, Math.min(1, alpha));
    context.fillRect(Math.round(start + x * cell), Math.round(start + y * cell), dot, dot);
  };
}

export function drawDots(canvas: HTMLCanvasElement, theme: Theme) {
  const put = prepare(canvas, ink[theme]);
  if (put) dotsOf(theme).forEach(put);
}

/** One picture falls apart and gathers as the other. Returns a function that stops it. */
export function morphDots(canvas: HTMLCanvasElement, from: Theme, to: Theme) {
  const [old, next] = [dotsOf(from), dotsOf(to)];
  const between = (a: number, b: number, share: number) => a + (b - a) * share;
  const moves = Array.from({ length: Math.max(old.length, next.length) }, (_, index) => {
    // Pictures with fewer dots use some of them twice, and those fade out or in.
    const start = old[index] ?? { ...old[(index * 7) % old.length]!, alpha: 0 };
    const end = next[index] ?? { ...next[(index * 7) % next.length]!, alpha: 0 };
    const angle = Math.atan2(start.y - MIDDLE, start.x - MIDDLE) + (Math.random() - 0.5) * 1.8;
    const reach = SPREAD * (0.35 + Math.random() * 0.65);
    return {
      start,
      end,
      x: Math.cos(angle) * reach,
      y: Math.sin(angle) * reach,
      delay: Math.random() * 0.22,
    };
  });

  let request = 0;
  let began = 0;
  const frame = (now: number) => {
    began ||= now;
    const time = Math.min(1, (now - began) / TIME);
    if (time === 1) return drawDots(canvas, to);
    const mix = Math.min(1, Math.max(0, (time * TIME - TURN[0]!) / (TURN[1]! - TURN[0]!)));
    const put = prepare(
      canvas,
      ink[from].map((part, index) => Math.round(between(part, ink[to][index]!, mix))),
    );
    for (const { start, end, x, y, delay } of moves) {
      const own = Math.min(1, Math.max(0, (time - delay) / (1 - 0.22)));
      const way = own * own * (3 - 2 * own);
      const apart = Math.sin(Math.PI * own);
      put?.({
        x: between(start.x, end.x, way) + x * apart,
        y: between(start.y, end.y, way) + y * apart,
        alpha: between(start.alpha, end.alpha, way),
      });
    }
    request = requestAnimationFrame(frame);
  };
  request = requestAnimationFrame(frame);
  return () => cancelAnimationFrame(request);
}
