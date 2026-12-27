import { useEffect, useEffectEvent } from "react";

/** `time` and `delta` are in seconds. */
export type FrameHandler = (time: number, delta: number) => void;

const handlers = new Set<FrameHandler>();
let request = 0;
let last = 0;

function run(now: number) {
  // After a hidden tab or a slow frame, continue gently instead of jumping.
  const delta = Math.min(0.05, last ? (now - last) / 1000 : 0);
  last = now;
  // While the intro moves, everything behind it waits, so the intro stays smooth.
  if (document.documentElement.dataset.intro !== "move") {
    for (const handler of handlers) handler(now / 1000, delta);
  }
  request = handlers.size ? requestAnimationFrame(run) : 0;
}

/** One animation loop shared by everything that moves. It stops when nothing needs it. */
export function subscribeFrame(handler: FrameHandler) {
  handlers.add(handler);
  if (!request) {
    last = 0;
    request = requestAnimationFrame(run);
  }
  return () => {
    handlers.delete(handler);
  };
}

export function useFrame(handler: FrameHandler, active = true) {
  const onFrame = useEffectEvent(handler);
  useEffect(() => {
    if (!active) return;
    return subscribeFrame((time, delta) => onFrame(time, delta));
  }, [active]);
}
