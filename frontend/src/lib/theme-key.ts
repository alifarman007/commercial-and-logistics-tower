// Apart from theme.ts, because the server needs these and cannot load the hooks in there.

export type Theme = "light" | "dark";

/** What people see before they choose. */
export const DEFAULT_THEME: Theme = "dark";
export const THEME_KEY = "cl-tower-theme";
