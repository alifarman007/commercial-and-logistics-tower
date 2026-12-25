import { useSyncExternalStore } from "react";

const CALM = "(prefers-reduced-motion: reduce)";
/** Same width as the `md` breakpoint. */
const WIDE = "(min-width: 56.25rem)";

export const prefersCalm = () => window.matchMedia(CALM).matches;
export const isWide = () => window.matchMedia(WIDE).matches;

function subscribeCalm(notify: () => void) {
  const query = window.matchMedia(CALM);
  query.addEventListener("change", notify);
  return () => query.removeEventListener("change", notify);
}

/** True when the person asked their device for less motion. */
export function useCalm() {
  return useSyncExternalStore(subscribeCalm, prefersCalm, () => false);
}
