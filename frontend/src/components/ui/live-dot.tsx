/** Green while live, grey while paused. */
export function LiveDot() {
  return (
    <span
      aria-hidden
      className="block size-2 rounded-full bg-ok ring-[0.25rem] ring-ok/15 transition-colors paused:bg-dim paused:ring-dim/15"
    />
  );
}
