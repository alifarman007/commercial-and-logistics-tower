import { cx } from "@/lib/cx";

/** The small breathing light next to anything that is live. It goes grey while paused. */
export function LiveDot({ className }: { className?: string }) {
  return (
    <span
      aria-hidden
      className={cx(
        "relative block shrink-0 rounded-full bg-ok transition-colors duration-300 paused:bg-dim",
        "after:absolute after:inset-0 after:animate-beat after:rounded-full after:bg-ok",
        "paused:after:animate-none paused:after:opacity-0",
        className ?? "size-2.5",
      )}
    />
  );
}
