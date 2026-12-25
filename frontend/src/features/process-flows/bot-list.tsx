"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef } from "react";
import { Badge } from "@/components/ui/badge";
import { cx } from "@/lib/cx";
import { playRuns, stepState, useRuns, type Run } from "./engine";
import { describeRun, stateOrder, stateTones, stateWords } from "./labels";
import { StepDot } from "./step-dot";
import { useProgress } from "./use-progress";

const row =
  "grid items-center gap-x-6 gap-y-3 px-4 sm:grid-cols-[minmax(0,1fr)_auto] md:grid-cols-[minmax(0,16rem)_minmax(0,1fr)_minmax(0,18rem)_1.25rem] desk:px-5";

/** All bots, one row each: 1, 2, 3, 4, Done. */
export function BotList() {
  const runs = useRuns();
  useEffect(() => playRuns(), []);

  return (
    <>
      <ul aria-label="Summary" className="mb-4 flex flex-wrap gap-x-6 gap-y-2">
        {stateOrder.map((state) => (
          <li key={state} className="flex items-center gap-2 text-small text-soft">
            <Badge tone={stateTones[state]}>{stateWords[state]}</Badge>
            <span className="tabular-nums">{runs.filter((run) => run.state === state).length}</span>
          </li>
        ))}
      </ul>
      <div className="overflow-hidden card">
        <div
          aria-hidden
          className={cx(row, "py-2.5 text-small font-medium text-dim max-md:hidden")}
        >
          <span>Bot</span>
          <span>Steps</span>
          <span>Status</span>
        </div>
        <ul>
          {runs.map((run) => (
            <BotRow key={run.bot.id} run={run} />
          ))}
        </ul>
      </div>
    </>
  );
}

function BotRow({ run }: { run: Run }) {
  const { bot, current, state } = run;
  const steps = useRef<HTMLDivElement>(null);
  useProgress(steps, run);

  return (
    <li
      className={cx(
        row,
        "border-t border-line py-3.5 transition-colors hover:bg-hover max-md:first:border-t-0",
      )}
    >
      <Link href={`/process-flows/${bot.id}`} className="group sm:col-start-1 sm:row-start-1">
        <b className="block font-semibold group-hover:text-cyan">{bot.name}</b>
        <span className="block text-small text-dim">{bot.where}</span>
      </Link>

      <div
        ref={steps}
        className="flex max-w-120 items-center sm:col-span-2 sm:row-start-2 md:col-span-1 md:col-start-2 md:row-start-1 md:max-w-160"
      >
        {[...bot.steps, "Done"].map((step, index) => {
          const last = index === bot.steps.length;
          const of = stepState(run, index);
          return (
            <span key={index} className="contents">
              {index > 0 && (
                <span
                  aria-hidden
                  className={cx("h-px flex-1", index <= current ? "bg-ok/60" : "bg-edge/60")}
                />
              )}
              <Link
                href={`/process-flows/${bot.id}?step=${index + 1}`}
                title={step}
                aria-label={`${last ? "Last step" : `Step ${index + 1}, ${step}`}: ${stateWords[of]}`}
                className="rounded-full"
              >
                <StepDot
                  state={of}
                  number={last ? undefined : index + 1}
                  className="size-9 text-small hover:border-white"
                />
              </Link>
            </span>
          );
        })}
      </div>

      <div className="sm:col-start-2 sm:row-start-1 sm:text-right md:col-start-3 md:text-left">
        <Badge tone={stateTones[state]}>{stateWords[state]}</Badge>
        <span className="mt-1 block text-small text-dim">{describeRun(run)}</span>
      </div>

      <ChevronRight aria-hidden className="size-4.5 text-dim max-md:hidden" strokeWidth={1.75} />
    </li>
  );
}
