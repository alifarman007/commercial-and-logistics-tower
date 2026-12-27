/**
 * Runs before the first paint, so the page never shows for a moment before the intro covers it.
 * `data-intro` on <html> says where the intro is: hold, move, open, or gone when it is over.
 * Without JavaScript or with reduced motion it is never set, and the page just shows. If something
 * breaks, the page is free after eight seconds.
 */
const start = `(() => {
  const root = document.documentElement;
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  root.dataset.intro = "hold";
  setTimeout(() => delete root.dataset.intro, 8000);
})()`;

export function IntroScript() {
  return <script dangerouslySetInnerHTML={{ __html: start }} />;
}
