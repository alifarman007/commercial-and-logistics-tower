"use client";

import { ArrowClockwiseIcon, HandPalmIcon } from "@phosphor-icons/react";
import { useRef, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import type { BotFix, LogLine } from "@/data/bots";
import { cx } from "@/lib/cx";
import { fixRun, replayFailure, stepState, type Run, type StepState } from "./engine";
import { stateText } from "./labels";

/** One step in detail: what happened, and how to fix it when it stopped. */
export function StepDetail({
  run,
  index,
  onClose,
  onReplay,
}: {
  run: Run;
  index: number;
  onClose: () => void;
  onReplay: (index: number) => void;
}) {
  const { bot } = run;
  const state = stepState(run, index);
  const last = index === bot.steps.length;

  return (
    <article
      key={`${bot.id}-${index}`}
      className="flex animate-reveal-top flex-col gap-3.5 rounded-xl bg-panel px-5 pt-4.5 pb-5 md:animate-reveal-left md:px-8 md:pt-6.5 md:pb-8"
    >
      <header className="flex items-center justify-between gap-3.5">
        <p className={cx("font-[620]", stateText[state])}>
          {last ? "Last step" : `Step ${index + 1} of ${bot.steps.length}`},{" "}
          {state === "stopped" ? "stopped" : state}
        </p>
        <button
          type="button"
          onClick={onClose}
          className="min-h-10 font-[550] text-soft transition-colors hover:text-cyan"
        >
          All steps
        </button>
      </header>
      <h2 className="heading text-[1.5rem] md:text-[1.875rem]">
        {last ? "Done" : bot.steps[index]}
      </h2>
      <Body run={run} index={index} state={state} last={last} onReplay={onReplay} />
    </article>
  );
}

function Body({
  run,
  index,
  state,
  last,
  onReplay,
}: {
  run: Run;
  index: number;
  state: StepState;
  last: boolean;
  onReplay: (index: number) => void;
}) {
  const { bot, addedLog } = run;
  const failure = bot.sample.state === "stopped" ? bot.sample : null;
  const failedHere = failure?.at === index;

  if (state === "stopped" && failure) {
    return (
      <>
        <Why>{failure.failure.reason}</Why>
        <Log lines={failure.failure.log} />
        <FixCard fix={failure.failure.fix} botId={bot.id} />
      </>
    );
  }

  if (last) {
    if (state !== "done") return <Why>This lights up when every step before it is green.</Why>;
    return (
      <>
        <Why>Everything went through. The receipt is saved on {bot.reference}.</Why>
        {failure && (
          <Button
            look="outline"
            className="self-start"
            onClick={() => {
              replayFailure(bot.id);
              onReplay(failure.at);
            }}
          >
            <ArrowClockwiseIcon aria-hidden weight="bold" className="size-4.5" />
            Show the failure again
          </Button>
        )}
      </>
    );
  }

  if (state === "done") {
    const finished = addedLog.at(-1)?.time;
    const minute = bot.sample.time;
    const lines: LogLine[] = failedHere
      ? [...(failure?.failure.log ?? []), ...addedLog]
      : [{ time: `${minute}:0${index + 1}`, text: "Started" }];
    return (
      <Log
        lines={lines}
        ending={{
          time:
            failedHere && finished
              ? finished
              : `${minute}:${9 + index * 6}`.replace(/:(\d)$/, ":0$1"),
          text: "Finished without problems",
        }}
      />
    );
  }

  if (state === "running") {
    return (
      <>
        <Why>The bot is working on this step now.</Why>
        {failedHere && addedLog.length > 0 && <Log lines={addedLog} />}
      </>
    );
  }

  return (
    <Why>
      {run.state === "waiting"
        ? `This bot starts at ${bot.sample.time}.`
        : `This step waits until step ${run.current + 1} is green.`}
    </Why>
  );
}

function Why({ children }: { children: React.ReactNode }) {
  return <p className="text-[1.09375rem] leading-[1.45] text-soft">{children}</p>;
}

function Log({ lines, ending }: { lines: LogLine[]; ending?: LogLine }) {
  return (
    <section>
      <h3 className="mb-2 font-[620]">What happened</h3>
      <ol className="text-small">
        {[...lines, ...(ending ? [ending] : [])].map((line, index) => (
          <li
            key={index}
            className={cx(
              "grid animate-rise grid-cols-[4.75rem_minmax(0,1fr)] gap-3 border-t border-line py-1.5",
              line === ending ? "text-ok" : line.problem ? "text-stop-soft" : "text-soft",
            )}
            style={{ animationDelay: `${260 + index * 110}ms` }}
          >
            <time className="text-dim tabular-nums">{line.time}</time>
            {line.text}
          </li>
        ))}
      </ol>
    </section>
  );
}

function FixCard({ fix, botId }: { fix: BotFix; botId: string }) {
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (fix.type === "field" && !input.current?.value.trim()) {
      setError(fix.missing);
      input.current?.focus();
      return;
    }
    fixRun(botId, false);
  };

  return (
    <form onSubmit={submit} className="mt-1 rounded-lg bg-cyan px-5 pt-4.5 pb-5 text-on-cyan">
      <h3 className="mb-2 font-display text-[1.375rem] leading-tight font-[720] tracking-[-0.03em]">
        Fix it
      </h3>
      {fix.type === "field" && (
        <>
          <label htmlFor="fix-value" className="mt-1 block text-small font-[620]">
            {fix.label}
          </label>
          <input
            ref={input}
            id="fix-value"
            autoComplete="off"
            defaultValue={fix.value}
            aria-invalid={error !== null}
            aria-describedby="fix-hint"
            onChange={() => setError(null)}
            className="mt-1.5 mb-2 h-12.5 w-full rounded-md bg-paper px-3.5 text-[1.0625rem] font-semibold text-on-paper focus-visible:outline-on-cyan"
          />
        </>
      )}
      <p
        id="fix-hint"
        role={error ? "alert" : undefined}
        className={cx("leading-[1.4]", error && "font-semibold")}
      >
        {error ?? fix.hint}
      </p>
      <div className="mt-4 flex flex-wrap gap-2">
        <Button look="dark" type="submit">
          <ArrowClockwiseIcon aria-hidden weight="bold" className="size-4.5" />
          {fix.type === "field" ? "Save and run again" : "Run this step again"}
        </Button>
        <Button look="dark-outline" onClick={() => fixRun(botId, true)}>
          <HandPalmIcon aria-hidden weight="bold" className="size-4.5" />
          Done by hand
        </Button>
      </div>
    </form>
  );
}
