import { useSyncExternalStore } from "react";
import { prefersCalm } from "./media";
import { DEFAULT_THEME, THEME_KEY, type Theme } from "./theme-key";

// Light or dark. The choice stays in this browser. `ThemeScript` sets it before the first paint.

const listeners = new Set<() => void>();
const currentTheme = (): Theme =>
  document.documentElement.dataset.theme === "light" ? "light" : "dark";

/** Changes the theme. The new one opens as a circle from `origin`, the button that was pressed. */
export function setTheme(theme: Theme, origin?: Element | null) {
  const root = document.documentElement;
  const apply = () => {
    root.dataset.theme = theme;
    listeners.forEach((notify) => notify());
  };
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    // private windows may refuse. The theme still changes until the page is closed.
  }
  if (!origin || !("startViewTransition" in document) || prefersCalm()) return apply();

  const box = origin.getBoundingClientRect();
  const x = box.left + box.width / 2;
  const y = box.top + box.height / 2;
  const reach = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
  root.dataset.switching = "";
  const change = document.startViewTransition(apply);
  change.ready
    .then(() =>
      root.animate(
        { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${reach}px at ${x}px ${y}px)`] },
        {
          duration: 620,
          easing: "cubic-bezier(0.5, 0, 0.2, 1)",
          pseudoElement: "::view-transition-new(root)",
        },
      ),
    )
    .catch(() => undefined);
  void change.finished.finally(() => delete root.dataset.switching);
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => listeners.delete(notify);
}

export function useTheme() {
  return useSyncExternalStore(subscribe, currentTheme, () => DEFAULT_THEME);
}
