"use client";

import { useRef } from "react";
import { useFrame } from "@/lib/frame";
import { useLive } from "@/lib/live";
import { useCalm } from "@/lib/media";

// Units of the drawing.
const WIDTH = 640;
const COUNT = 7;
const SPACING = 130;
const GATE = 280; // where the line is open
const LINE_Y = 118;
const TRAY_Y = 292;
const SPEED = 34; // per second
const EVERY = 4; // every fourth container drops out
const FALL_SECONDS = 0.7;
const WAIT_SECONDS = 9;
const START = 17; // begins with one container waiting in the tray

type Pose = { x: number; y: number; opacity: number; out: boolean };

/** Where container `slot` is after `time` seconds. */
function poseOf(slot: number, time: number): Pose {
  const travelled = time * SPEED + COUNT * SPACING;
  const first = Math.floor((travelled - WIDTH - SPACING) / SPACING);
  const number = first + ((((slot - first) % COUNT) + COUNT) % COUNT);
  const x = travelled - number * SPACING - 100;
  const stops = ((number % EVERY) + EVERY) % EVERY === 0;
  if (!stops || x <= GATE) return { x, y: LINE_Y, opacity: 1, out: false };

  const since = (x - GATE) / SPEED;
  const fall = Math.min(1, since / FALL_SECONDS);
  return {
    x: GATE,
    y: LINE_Y + (TRAY_Y - LINE_Y) * fall ** 2,
    opacity: Math.min(1, Math.max(0, WAIT_SECONDS - since)),
    out: true,
  };
}

/** Containers move along a line. Now and then one drops out and waits in the tray, in red. */
export function ExceptionLine() {
  const { live } = useLive();
  const calm = useCalm();
  const time = useRef(START);
  const root = useRef<SVGSVGElement>(null);

  useFrame((_, delta) => {
    time.current += delta;
    root.current?.querySelectorAll<SVGGElement>("[data-slot]").forEach((box) => {
      const pose = poseOf(Number(box.dataset.slot), time.current);
      box.setAttribute("transform", `translate(${pose.x.toFixed(1)} ${pose.y.toFixed(1)})`);
      box.style.opacity = String(pose.opacity);
      box.toggleAttribute("data-out", pose.out);
    });
  }, live && !calm);

  return (
    <svg
      ref={root}
      viewBox={`0 0 ${WIDTH} 440`}
      role="img"
      aria-label="Containers move along a line. Now and then one drops into a tray and turns red."
      className="h-auto w-full fill-none stroke-[#48667f] stroke-[1.5]"
    >
      {/* the line on both sides of the gate, with its rollers */}
      <path
        d={`M0 164H${GATE - 8}M${GATE + 108} 164H${WIDTH}M0 178H${GATE - 8}M${GATE + 108} 178H${WIDTH}`}
      />
      {Array.from({ length: 23 }, (_, index) => 14 + index * 28)
        .filter((x) => x < GATE - 12 || x > GATE + 112)
        .map((x) => (
          <circle key={x} cx={x} cy="171" r="4" opacity=".6" />
        ))}
      <path d={`M${GATE - 8} 164h116`} strokeDasharray="4 5" opacity=".7" />
      {/* the check above the gate */}
      <path d={`M${GATE - 22} 164V62H${GATE + 122}V164M${GATE + 36} 62v14h28V62`} />
      <path d={`M${GATE + 50} 76V104`} strokeDasharray="3 5" className="stroke-cyan" />
      {/* the tray */}
      <path d={`M${GATE - 24} 276V342H${GATE + 124}V276`} strokeWidth="2.5" />
      <text
        x={GATE + 50}
        y="378"
        textAnchor="middle"
        fontSize="17"
        className="fill-soft stroke-none"
      >
        Waits here for you
      </text>

      {Array.from({ length: COUNT }, (_, slot) => {
        const pose = poseOf(slot, START);
        return (
          <g
            key={slot}
            data-slot={slot}
            data-out={pose.out ? "" : undefined}
            transform={`translate(${pose.x.toFixed(1)} ${pose.y.toFixed(1)})`}
            opacity={pose.opacity}
            className="fill-panel data-out:fill-stop-tint data-out:stroke-stop"
          >
            <rect width="100" height="44" rx="2" />
            <path d={[20, 32, 44, 56, 68, 80].map((x) => `M${x} 10v24`).join("")} opacity=".5" />
          </g>
        );
      })}
    </svg>
  );
}
