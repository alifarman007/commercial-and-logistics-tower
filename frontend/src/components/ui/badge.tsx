import type { ReactNode } from "react";
import { cx } from "@/lib/cx";

const tones = {
  accent: "border-[#1b627a] bg-plate text-cyan",
  neutral: "border-line bg-raised text-soft",
  ok: "border-ok/35 bg-ok-tint text-ok",
  stop: "border-stop/40 bg-stop-tint text-stop",
};

export type BadgeTone = keyof typeof tones;

/** A short status in a small box. */
export function Badge({ tone, children }: { tone: BadgeTone; children: ReactNode }) {
  return (
    <span
      className={cx(
        "inline-flex items-center rounded-xs border px-2 py-0.5 text-micro font-[550] whitespace-nowrap",
        tones[tone],
      )}
    >
      {children}
    </span>
  );
}
