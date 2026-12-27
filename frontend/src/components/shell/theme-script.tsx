import { DEFAULT_THEME, THEME_KEY } from "@/lib/theme-key";

/** Runs before the first paint, so the page never flashes in the other theme. */
const start = `(() => {
  let theme;
  try { theme = localStorage.getItem("${THEME_KEY}"); } catch {}
  document.documentElement.dataset.theme = theme === "light" || theme === "dark" ? theme : "${DEFAULT_THEME}";
})()`;

export function ThemeScript() {
  return <script dangerouslySetInnerHTML={{ __html: start }} />;
}
