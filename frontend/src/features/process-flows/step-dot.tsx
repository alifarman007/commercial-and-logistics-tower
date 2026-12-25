import { cx } from "@/lib/cx";
import type { StepState } from "./engine";

const fills: Record<StepState, string> = {
  done: "bg-ok text-on-ok",
  stopped: "bg-stop text-on-stop",
  running: "text-cyan",
  waiting: "text-dim",
};

/** One step as a circle. While it runs, the cyan arc follows the `--progress` variable. */
export function StepDot({
  state,
  label,
  last,
  pulse,
  className = "size-11.5 text-body",
}: {
  state: StepState;
  label: React.ReactNode;
  last?: boolean;
  /** Draws attention to a stopped step. */
  pulse?: boolean;
  className?: string;
}) {
  const outlined = state === "running" || state === "waiting";
  return (
    <span
      className={cx(
        "relative grid shrink-0 place-items-center font-[650] transition-[background-color,color] duration-350",
        last ? "rounded-full" : "aspect-square rounded-full",
        fills[state],
        last && outlined && "inset-ring-[1.5px] inset-ring-edge",
        className,
      )}
    >
      {pulse && state === "stopped" && (
        <span className="absolute inset-0 animate-ping-once rounded-full ring-2 ring-stop" />
      )}
      {!last && outlined && (
        <svg
          viewBox="0 0 46 46"
          aria-hidden
          className="absolute inset-0 size-full -rotate-90 fill-none stroke-3"
        >
          <circle cx="23" cy="23" r="21" className="stroke-edge" />
          {state === "running" && (
            <circle
              cx="23"
              cy="23"
              r="21"
              pathLength="1"
              className="stroke-cyan [stroke-dasharray:1] [stroke-dashoffset:calc(1-var(--progress,0))]"
            />
          )}
        </svg>
      )}
      <span className="relative">{label}</span>
    </span>
  );
}
