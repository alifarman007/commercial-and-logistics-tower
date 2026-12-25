const CALM = "(prefers-reduced-motion: reduce)";
/** Same width as the `md` breakpoint. */
const WIDE = "(min-width: 56.25rem)";

export const prefersCalm = () => window.matchMedia(CALM).matches;
export const isWide = () => window.matchMedia(WIDE).matches;
