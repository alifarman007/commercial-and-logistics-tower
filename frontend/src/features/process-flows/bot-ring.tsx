"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { useFrame } from "@/lib/frame";
import { isWide, prefersCalm } from "@/lib/media";
import { motionOf, stepState, type Run, type StepState } from "./engine";
import { describeRun, stateText } from "./labels";

// Drawing size. The ring is an SVG of 520 x 520, so these are not screen pixels.
const SIZE = 520;
const CENTER = SIZE / 2;
const RADIUS = 194;
const HUB = 43;
/** Where the line to the details starts, as a part of the ring's width. */
export const LEAD_START = (CENTER + RADIUS + HUB * 1.14) / SIZE;

const looks: Record<StepState, { fill: string; stroke: string; text: string }> = {
  done: { fill: "#63e08f", stroke: "#63e08f", text: "#06210f" },
  stopped: { fill: "#ff6f61", stroke: "#ff6f61", text: "#2a0804" },
  running: { fill: "#08202e", stroke: "#1b627a", text: "#23dafc" },
  waiting: { fill: "#050e19", stroke: "#43576b", text: "#8fa2b3" },
};

const radians = (degrees: number) => (degrees * Math.PI) / 180;
const pointAt = (degrees: number) => ({
  x: CENTER + RADIUS * Math.cos(radians(degrees)),
  y: CENTER + RADIUS * Math.sin(radians(degrees)),
});
const place = (degrees: number, scale = 1) => {
  const { x, y } = pointAt(degrees);
  return `translate(${x.toFixed(2)} ${y.toFixed(2)}) scale(${scale})`;
};

/** A run as a ring of steps. The chosen step turns to the side where its details open. */
export function BotRing({
  run,
  selected,
  onSelect,
}: {
  run: Run;
  selected: number | null;
  onSelect: (index: number) => void;
}) {
  const { bot, current } = run;
  const count = bot.steps.length + 1;
  const slice = 360 / count;
  const angleOf = (index: number) => -90 + index * slice;

  const spin = useRef<SVGGElement>(null);
  const mover = useRef<SVGGElement>(null);
  const nodes = useRef<(SVGGElement | null)[]>([]);
  const arcs = useRef<(SVGCircleElement | null)[]>([]);
  const wires = useRef<(SVGPathElement | null)[]>([]);
  const halo = useRef<SVGCircleElement>(null);
  const rotation = useRef<{ now: number; speed: number } | null>(null);

  /** The rotation that brings the chosen step to the details: right on wide screens, down on small ones. */
  const target = (from: number) => {
    const goal = selected === null ? 0 : (isWide() ? 0 : 90) - angleOf(selected);
    return goal + Math.round((from - goal) / 360) * 360; // the short way round
  };

  const paint = (time: number) => {
    if (!rotation.current) return;
    const turn = rotation.current.now;
    const { progress, travel } = motionOf(bot.id);

    spin.current?.setAttribute("transform", `rotate(${turn.toFixed(2)} ${CENTER} ${CENTER})`);
    nodes.current.forEach((node, index) =>
      node?.setAttribute("transform", place(angleOf(index) + turn, selected === index ? 1.14 : 1)),
    );
    arcs.current.forEach((arc, index) => {
      const running = stepState(run, index) === "running";
      arc?.setAttribute("stroke-dashoffset", running ? (1 - progress).toFixed(3) : "1");
      arc?.setAttribute("opacity", running ? "1" : "0");
    });
    wires.current.forEach((wire, index) => {
      const filled = index + 1 < current ? 1 : index + 1 === current ? travel : 0;
      wire?.setAttribute("stroke-dashoffset", (1 - filled).toFixed(3));
      wire?.setAttribute("opacity", filled ? "1" : "0");
    });

    // a small container carries the work to the next step
    if (mover.current) {
      const moving = travel < 1 && current > 0;
      mover.current.setAttribute("opacity", moving ? "1" : "0");
      if (moving) {
        const angle = angleOf(current - 1) + slice * (0.24 + 0.52 * travel) + turn;
        mover.current.setAttribute(
          "transform",
          `${place(angle)} rotate(${(angle + 90).toFixed(1)})`,
        );
      }
    }

    // a stopped step calls for attention until someone opens it
    if (halo.current) {
      const calling = run.state === "stopped" && selected === null && !prefersCalm();
      const beat = calling ? (time % 2.2) / 1.5 : 1;
      halo.current.setAttribute("transform", place(angleOf(current) + turn));
      halo.current.setAttribute("r", String(HUB + (beat < 1 ? beat * 24 : 0)));
      halo.current.setAttribute("opacity", beat < 1 ? String((1 - beat) * 0.9) : "0");
    }
  };

  useLayoutEffect(() => {
    // Open with a turn into place. After that, changes are picked up by the frame loop.
    rotation.current ??= { now: prefersCalm() ? target(0) : -110, speed: 0 };
    if (prefersCalm()) rotation.current.now = target(rotation.current.now);
    paint(0);
  });

  useFrame((time, delta) => {
    const state = rotation.current;
    if (!state) return;
    const goal = target(state.now);
    if (prefersCalm()) {
      state.now = goal;
    } else {
      // a soft spring
      state.speed += ((goal - state.now) * 70 - state.speed * 15) * delta;
      state.now += state.speed * delta;
      if (Math.abs(goal - state.now) < 0.02 && Math.abs(state.speed) < 0.05) {
        state.now = goal;
        state.speed = 0;
      }
    }
    paint(time);
  });

  // Rendered once on the server, then only moved by `paint`.
  const [firstTurn] = useState(() => (selected === null ? 0 : -angleOf(selected)));
  const [headline, detail] = ringText(run, selected);
  const gap = ((HUB + 9) / RADIUS) * (180 / Math.PI);

  return (
    <div className="relative mx-auto aspect-square w-full max-w-110 self-start md:max-w-140">
      <svg viewBox={`0 0 ${SIZE} ${SIZE}`} aria-hidden className="size-full overflow-visible">
        <g
          ref={spin}
          fill="none"
          strokeWidth="4"
          transform={`rotate(${firstTurn} ${CENTER} ${CENTER})`}
        >
          {bot.steps.map((_, index) => {
            const from = pointAt(angleOf(index) + gap);
            const to = pointAt(angleOf(index + 1) - gap);
            const path = `M${from.x.toFixed(2)} ${from.y.toFixed(2)}A${RADIUS} ${RADIUS} 0 0 1 ${to.x.toFixed(2)} ${to.y.toFixed(2)}`;
            return (
              <g key={index}>
                <path d={path} className="stroke-line" strokeLinecap="round" />
                <path
                  ref={(element) => {
                    wires.current[index] = element;
                  }}
                  d={path}
                  pathLength="1"
                  strokeDasharray="1 1"
                  className="stroke-ok"
                  strokeDashoffset={index < current ? 0 : 1}
                />
              </g>
            );
          })}
        </g>

        <g ref={mover} opacity="0">
          <rect x="-19" y="-9" width="38" height="18" rx="2" className="fill-cyan" />
          <path
            d="M-10 -5V5M-3.5 -5V5M3.5 -5V5M10 -5V5"
            stroke="#050e19"
            strokeOpacity=".35"
            strokeWidth="2"
          />
        </g>

        <circle
          ref={halo}
          r={HUB}
          fill="none"
          strokeWidth="2"
          opacity="0"
          className="stroke-stop"
        />

        {Array.from({ length: count }, (_, index) => {
          const look = looks[stepState(run, index)];
          const last = index === count - 1;
          return (
            // The list next to the ring offers the same choices to the keyboard and to screen readers.
            <g
              key={index}
              ref={(element) => {
                nodes.current[index] = element;
              }}
              transform={place(angleOf(index) + firstTurn, selected === index ? 1.14 : 1)}
              onClick={() => onSelect(index)}
              className="cursor-pointer"
            >
              <circle
                r={HUB}
                fill={look.fill}
                stroke={look.stroke}
                strokeWidth="3"
                className="transition-[fill,stroke] duration-350"
              />
              <circle
                ref={(element) => {
                  arcs.current[index] = element;
                }}
                r={HUB}
                fill="none"
                strokeWidth="5"
                pathLength="1"
                strokeDasharray="1 1"
                strokeDashoffset="1"
                opacity="0"
                transform="rotate(-90)"
                className="stroke-cyan"
              />
              {last ? (
                <path
                  d="M-14 1l10 10L15 -11"
                  fill="none"
                  stroke={look.text}
                  strokeWidth="5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              ) : (
                <text
                  fill={look.text}
                  textAnchor="middle"
                  dominantBaseline="central"
                  className="font-display text-[21px] font-bold"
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
        className="pointer-events-none absolute inset-[27%] flex flex-col items-center justify-center gap-2 text-center"
      >
        <b
          className={`font-display text-[clamp(1.5rem,6vw,2.5rem)] leading-none font-[720] tracking-[-0.04em] [font-stretch:104%] ${run.state === "waiting" ? "text-ink" : stateText[run.state]}`}
        >
          {headline}
        </b>
        <span className="max-w-[22ch] text-[1.03125rem] leading-[1.35] text-soft">{detail}</span>
      </p>
    </div>
  );
}

function ringText(run: Run, selected: number | null): [string, string] {
  const { bot, state, current } = run;
  if (state === "stopped") {
    return [
      "Stopped",
      selected === null ? `Open step ${current + 1} to see why` : (bot.steps[current] ?? ""),
    ];
  }
  if (state === "running") return ["Running", bot.steps[current] ?? "Finishing"];
  if (state === "waiting") return ["Waiting", `Starts at ${bot.sample.time}`];
  return ["Done", describeRun(run)[1]];
}
