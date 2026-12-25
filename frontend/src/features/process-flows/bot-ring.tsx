"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { cx } from "@/lib/cx";
import { useFrame } from "@/lib/frame";
import { isWide, prefersCalm } from "@/lib/media";
import { motionOf, stepState, type Run, type StepState } from "./engine";
import { describeRun, stateWords } from "./labels";

// Drawing size. The ring is an SVG of 440 x 440, so these are not screen pixels.
const SIZE = 440;
const CENTER = SIZE / 2;
const RADIUS = 172;
const DOT = 32;
const GROW = 1.12; // the chosen step
/** Where the line to the details starts, as a part of the ring's width. */
export const LEAD_START = (CENTER + RADIUS + DOT * GROW) / SIZE;

const looks: Record<StepState, { circle: string; text: string }> = {
  done: { circle: "fill-ok stroke-ok", text: "fill-on-ok stroke-on-ok" },
  stopped: { circle: "fill-stop stroke-stop", text: "fill-on-stop stroke-on-stop" },
  running: { circle: "fill-plate stroke-[#1b627a]", text: "fill-cyan stroke-cyan" },
  waiting: { circle: "fill-panel stroke-edge", text: "fill-dim stroke-dim" },
};

const stateText: Record<StepState, string> = {
  done: "text-ok",
  stopped: "text-stop",
  running: "text-cyan",
  waiting: "text-ink",
};

const pointAt = (degrees: number) => {
  const angle = (degrees * Math.PI) / 180;
  return {
    x: (CENTER + RADIUS * Math.cos(angle)).toFixed(2),
    y: (CENTER + RADIUS * Math.sin(angle)).toFixed(2),
  };
};
const place = (degrees: number, scale = 1) => {
  const { x, y } = pointAt(degrees);
  return `translate(${x} ${y}) scale(${scale})`;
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
  const halo = useRef<SVGCircleElement>(null);
  const nodes = useRef<(SVGGElement | null)[]>([]);
  const arcs = useRef<(SVGCircleElement | null)[]>([]);
  const wires = useRef<(SVGPathElement | null)[]>([]);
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
      node?.setAttribute("transform", place(angleOf(index) + turn, selected === index ? GROW : 1)),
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
    const moving = travel < 1 && current > 0;
    mover.current?.setAttribute("opacity", moving ? "1" : "0");
    if (moving) {
      const angle = angleOf(current - 1) + slice * (0.24 + 0.52 * travel) + turn;
      mover.current?.setAttribute(
        "transform",
        `${place(angle)} rotate(${(angle + 90).toFixed(1)})`,
      );
    }

    // a stopped step calls for attention until someone opens it
    const calling = run.state === "stopped" && selected === null && !prefersCalm();
    const beat = calling ? (time % 2.6) / 1.6 : 1;
    halo.current?.setAttribute("transform", place(angleOf(current) + turn));
    halo.current?.setAttribute("r", String(DOT + (beat < 1 ? beat * 15 : 0)));
    halo.current?.setAttribute("opacity", beat < 1 ? String((1 - beat) * 0.8) : "0");
  };

  useLayoutEffect(() => {
    // Open with a short turn into place. After that, changes are picked up by the frame loop.
    rotation.current ??= { now: target(0) - (prefersCalm() ? 0 : 36), speed: 0 };
    if (prefersCalm()) rotation.current.now = target(rotation.current.now);
    paint(0);
  });

  useFrame((time, delta) => {
    const state = rotation.current;
    if (!state) return;
    const goal = target(state.now);
    // a spring that stops without swinging over
    state.speed += ((goal - state.now) * 60 - state.speed * 15.5) * delta;
    state.now += state.speed * delta;
    if (prefersCalm() || (Math.abs(goal - state.now) < 0.02 && Math.abs(state.speed) < 0.05)) {
      state.now = goal;
      state.speed = 0;
    }
    paint(time);
  });

  // Rendered once on the server, then only moved by `paint`.
  const [firstTurn] = useState(() => (selected === null ? 0 : -angleOf(selected)));
  const gap = ((DOT + 8) / RADIUS) * (180 / Math.PI);

  return (
    <div className="relative mx-auto aspect-square w-full max-w-104">
      {/* The list next to the ring offers the same choices to the keyboard and to screen readers. */}
      <svg viewBox={`0 0 ${SIZE} ${SIZE}`} aria-hidden className="size-full overflow-visible">
        <g
          ref={spin}
          transform={`rotate(${firstTurn} ${CENTER} ${CENTER})`}
          className="fill-none stroke-[2.5]"
        >
          {bot.steps.map((_, index) => {
            const from = pointAt(angleOf(index) + gap);
            const to = pointAt(angleOf(index + 1) - gap);
            const path = `M${from.x} ${from.y}A${RADIUS} ${RADIUS} 0 0 1 ${to.x} ${to.y}`;
            return (
              <g key={index}>
                <path d={path} className="stroke-line" />
                <path
                  ref={(element) => {
                    wires.current[index] = element;
                  }}
                  d={path}
                  pathLength="1"
                  strokeDasharray="1 1"
                  strokeDashoffset={index < current ? 0 : 1}
                  className="stroke-ok"
                />
              </g>
            );
          })}
        </g>

        <g ref={mover} opacity="0">
          <rect x="-15" y="-7" width="30" height="14" rx="1.5" className="fill-cyan" />
          <path
            d="M-8 -4V4M-2.7 -4V4M2.7 -4V4M8 -4V4"
            strokeOpacity=".4"
            strokeWidth="1.6"
            className="stroke-on-cyan"
          />
        </g>

        <circle ref={halo} r={DOT} opacity="0" className="fill-none stroke-stop stroke-2" />

        {Array.from({ length: count }, (_, index) => {
          const look = looks[stepState(run, index)];
          return (
            <g
              key={index}
              ref={(element) => {
                nodes.current[index] = element;
              }}
              transform={place(angleOf(index) + firstTurn, selected === index ? GROW : 1)}
              onClick={() => onSelect(index)}
              className="group cursor-pointer"
            >
              <circle
                r={DOT + 6}
                className="fill-transparent stroke-transparent stroke-[1.5] transition-colors group-hover:stroke-edge"
              />
              <circle
                r={DOT}
                className={cx("stroke-2 transition-[fill,stroke] duration-300", look.circle)}
              />
              <circle
                ref={(element) => {
                  arcs.current[index] = element;
                }}
                r={DOT}
                pathLength="1"
                strokeDasharray="1 1"
                strokeDashoffset="1"
                opacity="0"
                transform="rotate(-90)"
                className="fill-none stroke-cyan stroke-[3.5]"
              />
              {index === count - 1 ? (
                <path
                  d="M-10 1l7 7L11 -7"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className={cx("fill-none! stroke-[3.5]", look.text)}
                />
              ) : (
                <text
                  textAnchor="middle"
                  dominantBaseline="central"
                  className={cx("stroke-none! font-display text-[17px] font-bold", look.text)}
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
        className="pointer-events-none absolute inset-[25%] flex flex-col items-center justify-center gap-1.5 text-center"
      >
        <b className={cx("heading text-[1.875rem] transition-colors", stateText[run.state])}>
          {stateWords[run.state]}
        </b>
        <span className="text-small text-soft">{describeRun(run)}</span>
      </p>
    </div>
  );
}
