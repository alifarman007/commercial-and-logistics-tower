import { Check } from "lucide-react";
import { cx } from "@/lib/cx";
import type { StepState } from "./engine";

const looks: Record<StepState, string> = {
  done: "border-ok/60 bg-ok-tint text-ok",
  stopped: "border-stop bg-stop text-on-stop",
  running: "border-[#1b627a] bg-plate text-cyan",
  waiting: "border-edge text-dim",
};

/** One step as a circle. While it runs, the cyan arc follows the `--progress` variable. */
export function StepDot({
  state,
  number,
  className = "size-9 text-small",
}: {
  state: StepState;
  /** Leave it out for the last circle, "Done". It shows a tick. */
  number?: number;
  className?: string;
}) {
  return (
    <span
      className={cx(
        "relative grid shrink-0 place-items-center rounded-full border-[1.5px] font-semibold tabular-nums transition-colors",
        looks[state],
        className,
      )}
    >
      {state === "running" && (
        <svg
          viewBox="0 0 40 40"
          aria-hidden
          className="absolute -inset-[1.5px] -rotate-90 overflow-visible fill-none stroke-cyan stroke-[2.5]"
        >
          <circle
            cx="20"
            cy="20"
            r="19"
            pathLength="1"
            className="[stroke-dasharray:1] [stroke-dashoffset:calc(1-var(--progress,0))]"
          />
        </svg>
      )}
      {number ?? <Check aria-hidden className="size-[45%]" strokeWidth={2.4} />}
    </span>
  );
}
