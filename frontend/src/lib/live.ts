import { useSyncExternalStore } from "react";
import { dhakaTime, type DhakaTime } from "./clock";

// Live monitoring, on or paused. Everything that moves by itself reads this.

type LiveState = { live: boolean; pausedAt: DhakaTime | null };

const initial: LiveState = { live: true, pausedAt: null };
let state = initial;
const listeners = new Set<() => void>();

export const isLive = () => state.live;

export function toggleLive() {
  state = state.live ? { live: false, pausedAt: dhakaTime() } : initial;
  document.documentElement.toggleAttribute("data-paused", !state.live); // for `paused:` styles
  listeners.forEach((notify) => notify());
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => listeners.delete(notify);
}

export function useLive() {
  return useSyncExternalStore(
    subscribe,
    () => state,
    () => initial,
  );
}
