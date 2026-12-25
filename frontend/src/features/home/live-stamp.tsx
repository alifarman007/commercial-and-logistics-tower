"use client";

import { useDhakaTime } from "@/lib/clock";
import { useLive } from "@/lib/live";

/** "Live operations", the date and the time. Stands still while monitoring is paused. */
export function LiveStamp() {
  const now = useDhakaTime();
  const { live, pausedAt } = useLive();
  const time = live ? now : pausedAt;
  return (
    <p className="mb-6 min-h-[1.4em] font-mono text-micro font-medium text-cyan uppercase sm:tracking-[0.08em] paused:text-dim">
      {live ? "Live operations" : "Paused"}
      {time && ` · ${time.day} ${time.year} · ${time.minute}`}
      {time && <span className="max-sm:hidden"> UTC+6</span>}
    </p>
  );
}
