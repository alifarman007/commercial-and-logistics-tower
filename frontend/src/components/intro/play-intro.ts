// The moves of the intro, in milliseconds. To make it faster or slower, change these.
const SHOW = 1300; // the full name stands in the middle, counted from the first paint
const CLOSE = 600; // Commercial And Logistics Tower becomes C & L Tower
const REST = 90;
const FLY = 820; // to its place in the menu
const OPEN_AT = 0.42; // the circle opens when this part of the flight is over
const OPEN = 950;

const FRAMES = 32; // steps in which the curved flight is described

const between = (from: number, to: number, share: number) => from + (to - from) * share;
const smooth = (t: number) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2);

/** Resolves with true when the intro is over, and with false when it was taken away. */
export async function playIntro(root: HTMLElement, stop: AbortSignal): Promise<boolean> {
  const page = document.documentElement;
  if (!page.dataset.intro) return true;

  const skip = new AbortController();
  const end = AbortSignal.any([stop, skip.signal]);
  const onSkip = () => skip.abort();
  for (const event of ["pointerdown", "keydown", "wheel"] as const) {
    window.addEventListener(event, onSkip, { signal: end, passive: true });
  }

  try {
    await Promise.all([document.fonts.ready, wait(SHOW - sinceFirstPaint(), end)]);
    end.throwIfAborted();
    await move(root, end);
  } catch (reason) {
    if (!end.aborted) console.error(reason);
    if (stop.aborted) return false;
    page.dataset.intro = "open";
    await root
      .animate({ opacity: [1, 0] }, { duration: 200, fill: "forwards" })
      .finished.catch(() => undefined);
  }
  delete page.dataset.intro; // the real logo and name take over
  skip.abort();
  return true;
}

async function move(root: HTMLElement, end: AbortSignal) {
  const page = document.documentElement;
  const play = (element: Element, frames: Keyframe[], options: KeyframeAnimationOptions) => {
    const animation = element.animate(frames, { fill: "forwards", ...options });
    end.addEventListener("abort", () => animation.pause(), { once: true });
    return Promise.race([animation.finished, aborted(end)]);
  };
  const all = (selector: string) => [...root.querySelectorAll<HTMLElement>(selector)];
  page.dataset.intro = "move";

  // 1. The name closes.
  const and = root.querySelector<HTMLElement>("[data-intro-and]")!;
  const sign = root.querySelector<HTMLElement>('[data-intro-letter="&"]')!;
  const width = (element: HTMLElement) => element.getBoundingClientRect().width;
  const close = { duration: CLOSE, easing: "cubic-bezier(0.7, 0, 0.2, 1)" };
  await Promise.all([
    ...all("[data-intro-rest]").flatMap((rest) => [
      play(rest, [{ width: `${width(rest)}px` }, { width: 0 }], close),
      play(rest, [{ opacity: 1 }, { opacity: 0 }], { duration: CLOSE * 0.6, easing: "ease-in" }),
    ]),
    play(and.parentElement!, [{ width: `${width(and)}px` }, { width: `${width(sign)}px` }], close),
    play(and, [{ opacity: 1 }, { opacity: 0 }], { duration: CLOSE * 0.45 }),
    play(sign, [{ opacity: 0 }, { opacity: 1 }], { duration: CLOSE * 0.45, delay: CLOSE * 0.4 }),
  ]);
  await wait(REST, end);

  // 2. Every part flies to the same part in the menu.
  const home = [...document.querySelectorAll<HTMLElement>("[data-brand]")].find(
    (brand) => brand.getClientRects().length, // the sidebar or the top bar, whichever shows
  );
  if (!home) throw new Error("The intro has no logo to fly to");
  const pieces = all("[data-intro-piece]");
  const logo = pieces[0]!.getBoundingClientRect();
  // On phones the logo stands above the name. It leaves first, so the name does not cross it.
  const stacked = root.querySelector(".intro-name")!.getBoundingClientRect().top > logo.bottom;
  const flights = pieces.map((piece) => {
    const late = stacked && piece !== pieces[0];
    const box = piece.getBoundingClientRect();
    const [from, to] = placesOf(piece, home);
    const scale = to.height / from.height;
    const x = to.left - box.left - (from.left - box.left) * scale;
    const y = to.top - box.top - (from.top - box.top) * scale;
    const shown = Number(getComputedStyle(piece).opacity);
    const frames = Array.from({ length: FRAMES + 1 }, (_, index) => {
      const t = index / FRAMES;
      const way = smooth(t);
      // up a little earlier than to the side, which bends the way
      const rise = smooth(late ? Math.max(0, (t - 0.25) / 0.75) : Math.min(1, t * 1.08));
      return {
        opacity: between(shown, 1, way),
        transform: `translate(${between(0, x, way)}px, ${between(0, y, rise)}px) scale(${between(1, scale, way)})`,
      };
    });
    piece.style.transformOrigin = "0 0";
    return play(piece, frames, { duration: FLY });
  });

  // 3. A circle opens around the logo in the menu and shows the page.
  const target = home.getBoundingClientRect();
  const x = target.left + target.width / 2;
  const y = target.top + target.height / 2;
  const reach = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y)) + 40;
  const backdrop = root.querySelector<HTMLElement>("[data-intro-backdrop]")!;
  backdrop.style.setProperty("--x", `${x}px`);
  backdrop.style.setProperty("--y", `${y}px`);
  const opening = wait(FLY * OPEN_AT, end).then(() => {
    page.dataset.intro = "open";
    return play(backdrop, [{ "--open": "0px" }, { "--open": `${reach}px` }], {
      duration: OPEN,
      easing: "cubic-bezier(0.5, 0, 0.2, 1)",
    });
  });
  await Promise.all([...flights, opening]);
}

/** Where a part is now, and where the same part is in the menu. */
function placesOf(piece: HTMLElement, home: HTMLElement): [DOMRect, DOMRect] {
  const name = piece.dataset.introPiece!;
  const letter = piece.querySelector(`[data-intro-letter="${name}"]`);
  if (!letter) {
    const same = home.querySelector(`[data-brand-part="${name}"]`)!;
    return [piece.getBoundingClientRect(), same.getBoundingClientRect()];
  }
  const text = home.querySelector('[data-brand-part="name"]')!.firstChild!;
  return [letterBox(letter.firstChild!, 0), letterBox(text, text.textContent!.indexOf(name))];
}

function letterBox(text: Node, index: number) {
  const range = document.createRange();
  range.setStart(text, index);
  range.setEnd(text, index + 1);
  return range.getBoundingClientRect();
}

function sinceFirstPaint() {
  const paint = performance.getEntriesByName("first-contentful-paint")[0]?.startTime;
  return paint === undefined ? 0 : performance.now() - paint;
}

const aborted = (signal: AbortSignal) =>
  new Promise<never>((_, reject) => {
    const fail = () => reject(signal.reason);
    if (signal.aborted) fail();
    else signal.addEventListener("abort", fail, { once: true });
  });

const wait = (time: number, signal: AbortSignal) =>
  Promise.race([
    new Promise<void>((resolve) => setTimeout(resolve, Math.max(0, time))),
    aborted(signal),
  ]);
