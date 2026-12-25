"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import { useFrame } from "@/lib/frame";
import { cx } from "@/lib/cx";
import { motionOf, playRuns, stepState, useRuns, type Run } from "./engine";
import { describeRun, stateText, stepWords } from "./labels";
import { StepDot } from "./step-dot";

/** All bots, one row each: 1, 2, 3, 4, Done. */
export function BotList() {
  const runs = useRuns();
  useEffect(() => playRuns(), []);

  return (
    <ul className="border-b border-line">
      {runs.map((run, index) => (
        <BotRow key={run.bot.id} run={run} order={index} />
      ))}
    </ul>
  );
}

function BotRow({ run, order }: { run: Run; order: number }) {
  const { bot, current, state } = run;
  const track = useRef<HTMLDivElement>(null);
  const [headline, detail] = describeRun(run);

  useFrame(() => {
    const { progress, travel } = motionOf(bot.id);
    track.current?.style.setProperty("--progress", progress.toFixed(3));
    track.current?.style.setProperty("--travel", travel.toFixed(3));
  }, state === "running");

  return (
    <li
      className="grid animate-rise items-center gap-x-8 gap-y-3 border-t border-line py-4.25 sm:grid-cols-[minmax(0,1fr)_auto] md:grid-cols-[minmax(11.5rem,15.5rem)_minmax(0,1fr)_minmax(9.5rem,11.75rem)]"
      style={{ animationDelay: `${order * 28}ms` }}
    >
      <Link
        href={`/process-flows/${bot.id}`}
        className="transition-colors hover:text-cyan sm:col-start-1 sm:row-start-1"
      >
        <b className="block text-[1.125rem] leading-[1.3] font-[620]">{bot.name}</b>
        <small className="block text-small leading-[1.35] text-dim">{bot.where}</small>
      </Link>

      <div
        ref={track}
        className="flex items-center sm:col-span-2 sm:col-start-1 sm:row-start-2 md:col-span-1 md:col-start-2 md:row-start-1"
      >
        {[...bot.steps, "Done"].map((step, index) => {
          const last = index === bot.steps.length;
          const of = stepState(run, index);
          return (
            <span key={index} className="contents">
              {index > 0 && <Wire full={index < current} moving={index === current} />}
              <Link
                href={`/process-flows/${bot.id}?step=${index + 1}`}
                title={step}
                aria-label={`${last ? "Last step" : `Step ${index + 1}, ${step}`}: ${stepWords[of]}`}
                className="rounded-full transition-transform duration-300 ease-swiss hover:scale-110"
              >
                <StepDot
                  state={of}
                  last={last}
                  pulse
                  label={last ? "Done" : index + 1}
                  className={cx("h-10 md:h-11.5", last ? "px-3.25 md:px-4.5" : "w-10 md:w-11.5")}
                />
              </Link>
            </span>
          );
        })}
      </div>

      <p
        className={cx(
          "text-small leading-[1.35] text-dim sm:col-start-2 sm:row-start-1 sm:text-right md:col-start-3 md:text-left",
        )}
      >
        <b className={cx("block text-[1.03125rem] font-[620]", stateText[state])}>{headline}</b>
        {detail}
      </p>
    </li>
  );
}

/** The line between two circles. It fills while the bot moves to the next one. */
function Wire({ full, moving }: { full: boolean; moving: boolean }) {
  return (
    <span aria-hidden className="h-0.75 flex-1 bg-line">
      <span
        className="block h-full origin-left bg-ok"
        style={{ transform: `scaleX(${full ? 1 : moving ? "var(--travel, 1)" : 0})` }}
      />
    </span>
  );
}
