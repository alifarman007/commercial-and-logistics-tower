"use client";

import { useRef } from "react";
import { cx } from "@/lib/cx";
import { stepState, type Run, type StepState } from "./engine";
import { describeRun, stateWords } from "./labels";
import { useProgress } from "./use-progress";

// Drawing size. The ring is an SVG of 400 x 400, so these are not screen pixels.
const CENTER = 200;
const RADIUS = 160;
const DOT = 27;

const looks: Record<StepState, { circle: string; text: string }> = {
  done: { circle: "fill-ok-tint stroke-ok/70", text: "fill-ok stroke-ok" },
  stopped: { circle: "fill-stop stroke-stop", text: "fill-on-stop stroke-on-stop" },
  running: { circle: "fill-plate stroke-[#1b627a]", text: "fill-cyan stroke-cyan" },
  waiting: { circle: "fill-panel stroke-edge", text: "fill-dim stroke-dim" },
};

const pointAt = (degrees: number) => {
  const angle = (degrees * Math.PI) / 180;
  return {
    x: +(CENTER + RADIUS * Math.cos(angle)).toFixed(2),
    y: +(CENTER + RADIUS * Math.sin(angle)).toFixed(2),
  };
};

/** A run as a ring of steps: 1 at the top, then clockwise to "Done". */
export function BotRing({
  run,
  selected,
  onSelect,
}: {
  run: Run;
  selected: number | null;
  onSelect: (index: number) => void;
}) {
  const { bot, current, state } = run;
  const root = useRef<HTMLDivElement>(null);
  useProgress(root, run);

  const count = bot.steps.length + 1;
  const angleOf = (index: number) => -90 + (index * 360) / count;
  const gap = ((DOT + 6) / RADIUS) * (180 / Math.PI);

  return (
    <div ref={root} className="relative mx-auto aspect-square w-full max-w-96">
      {/* The list next to the ring offers the same choices to the keyboard and to screen readers. */}
      <svg viewBox="0 0 400 400" aria-hidden className="size-full">
        {bot.steps.map((_, index) => {
          const from = pointAt(angleOf(index) + gap);
          const to = pointAt(angleOf(index + 1) - gap);
          return (
            <path
              key={index}
              d={`M${from.x} ${from.y}A${RADIUS} ${RADIUS} 0 0 1 ${to.x} ${to.y}`}
              className={cx(
                "fill-none stroke-2 transition-colors",
                index < current ? "stroke-ok/70" : "stroke-line",
              )}
            />
          );
        })}

        {Array.from({ length: count }, (_, index) => {
          const { x, y } = pointAt(angleOf(index));
          const of = stepState(run, index);
          const look = looks[of];
          return (
            <g
              key={index}
              transform={`translate(${x} ${y})`}
              onClick={() => onSelect(index)}
              className="group cursor-pointer"
            >
              <circle
                r={DOT + 6}
                className={cx(
                  "fill-transparent stroke-2 transition-colors",
                  selected === index ? "stroke-ink" : "stroke-transparent group-hover:stroke-edge",
                )}
              />
              <circle r={DOT} className={cx("stroke-2 transition-colors", look.circle)} />
              {of === "running" && (
                <circle
                  r={DOT}
                  pathLength="1"
                  transform="rotate(-90)"
                  className="fill-none stroke-cyan stroke-3 [stroke-dasharray:1] [stroke-dashoffset:calc(1-var(--progress,0))]"
                />
              )}
              {index === count - 1 ? (
                <path
                  d="M-9 1l6 6 12-13"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className={cx("fill-none! stroke-3", look.text)}
                />
              ) : (
                <text
                  textAnchor="middle"
                  dominantBaseline="central"
                  className={cx("stroke-none! text-[17px] font-semibold", look.text)}
                >
                  {index + 1}
                </text>
              )}
            </g>
          );
        })}
      </svg>

      <p
        aria-live="polite"
        className="pointer-events-none absolute inset-[24%] flex flex-col items-center justify-center gap-1 text-center"
      >
        <b className="heading text-[1.375rem]">{stateWords[state]}</b>
        <span className="text-small text-dim">{describeRun(run)}</span>
      </p>
    </div>
  );
}
