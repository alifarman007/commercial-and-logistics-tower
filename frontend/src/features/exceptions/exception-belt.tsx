"use client";

import { useRef } from "react";
import { cx } from "@/lib/cx";
import { useFrame } from "@/lib/frame";
import { useLive } from "@/lib/live";
import { useCalm } from "@/lib/media";

// Drawing units of the SVG.
const COUNT = 11;
const SPACING = 150;
const GATE = 700; // where the line is open
const SPEED = 62; // per second
const EVERY = 4; // every fourth container drops out
const START = 4.2; // begins just before one drops
const CALM = 7; // a moment with one in the tray, for people who want no motion

type Pose = { x: number; y: number; opacity: number; cyan: boolean };

/** Where container `slot` is after `time` seconds. */
function poseOf(slot: number, time: number): Pose {
  const travelled = time * SPEED + 1080;
  const first = Math.floor((travelled - 1240) / SPACING);
  const number = first + ((((slot - first) % COUNT) + COUNT) % COUNT);
  const x = travelled - number * SPACING - 100;
  const drops = ((number % EVERY) + EVERY) % EVERY === 0;
  if (!drops || x <= GATE) return { x, y: 86, opacity: 1, cyan: false };

  const since = (x - GATE) / SPEED;
  const fall = Math.min(1, since / 0.55);
  const bounce = since > 0.55 && since < 0.85 ? Math.sin(((since - 0.55) / 0.3) * Math.PI) * 14 : 0;
  return {
    x: GATE,
    y: 86 + 218 * fall ** 2 - bounce,
    opacity: since > 7 ? Math.max(0, 1 - (since - 7) / 0.7) : 1,
    cyan: true,
  };
}

const views = [
  { box: "470 40 560 372", show: "sm:hidden", text: 23, textY: 392 },
  { box: "300 40 900 372", show: "hidden sm:block desk:hidden", text: 20, textY: 386 },
  { box: "0 0 1200 400", show: "hidden desk:block", text: 17, textY: 386 },
];

/** Containers move along a line. Now and then one drops out and waits in the tray, in cyan. */
export function ExceptionBelt() {
  const { live } = useLive();
  const calm = useCalm();
  const time = useRef(START);
  const root = useRef<HTMLDivElement>(null);

  useFrame((_, delta) => {
    time.current += delta;
    root.current?.querySelectorAll<SVGGElement>("[data-slot]").forEach((box) => {
      const pose = poseOf(Number(box.dataset.slot), time.current);
      box.setAttribute("transform", `translate(${pose.x.toFixed(1)} ${pose.y.toFixed(1)})`);
      box.style.opacity = String(pose.opacity);
      box.toggleAttribute("data-out", pose.cyan);
    });
  }, live && !calm);

  return (
    <div
      ref={root}
      role="img"
      aria-label="Containers move along a line. Every few seconds one drops into a tray and turns cyan."
    >
      {views.map(({ box, show, text, textY }) => (
        <svg key={box} viewBox={box} aria-hidden className={cx("h-auto w-full", show)}>
          <path
            d={`M0 132H${GATE - 8}M${GATE + 108} 132H1200`}
            className="stroke-edge"
            strokeWidth="3"
          />
          <path
            d={`M${GATE - 26} 292V352H${GATE + 126}V292`}
            fill="none"
            className="stroke-soft"
            strokeWidth="3"
            strokeLinejoin="round"
          />
          <text x={GATE + 50} y={textY} textAnchor="middle" fontSize={text} className="fill-soft">
            Waits here for you
          </text>
          {Array.from({ length: COUNT }, (_, slot) => {
            const pose = poseOf(slot, calm ? CALM : START);
            return (
              <g
                key={`${slot}-${calm}`}
                data-slot={slot}
                data-out={pose.cyan ? "" : undefined}
                transform={`translate(${pose.x.toFixed(1)} ${pose.y.toFixed(1)})`}
                opacity={pose.opacity}
                className="fill-steel data-out:fill-cyan"
              >
                <rect width="100" height="44" rx="3" />
                <path
                  d={[20, 32, 44, 56, 68, 80].map((x) => `M${x} 7V37`).join("")}
                  className="stroke-page"
                  strokeOpacity=".32"
                  strokeWidth="3"
                />
              </g>
            );
          })}
        </svg>
      ))}
    </div>
  );
}
