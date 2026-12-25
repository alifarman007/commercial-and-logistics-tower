"use client";

import { useDhakaTime } from "@/lib/clock";
import { cx } from "@/lib/cx";

/** Bangladesh time in one line: the time on the left, the day on the right. */
export function Clock({ className }: { className?: string }) {
  const now = useDhakaTime();
  return (
    <p
      className={cx(
        "flex shrink-0 items-baseline justify-between gap-2 font-mono whitespace-nowrap",
        className,
      )}
    >
      <span className="text-small font-[560] text-[#d3dee8]">{now?.second ?? "--:--:--"}</span>
      <span className="text-micro tracking-[-0.02em] text-dim">{now && `${now.day} · `}UTC+6</span>
    </p>
  );
}
