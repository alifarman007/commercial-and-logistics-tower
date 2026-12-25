"use client";

import { ArrowLeft, RotateCw } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { BotFix, LogLine } from "@/data/bots";
import { cx } from "@/lib/cx";
import { fixRun, replayFailure, stepState, type Run, type StepState } from "./engine";
import { stateTones, stateWords } from "./labels";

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
    <article className="flex animate-slide flex-col gap-4">
      <button
        type="button"
        onClick={onClose}
        className="inline-flex items-center gap-1.5 self-start text-small text-dim transition-colors hover:text-cyan"
      >
        <ArrowLeft aria-hidden className="size-4" strokeWidth={1.75} />
        All steps
      </button>
      <header className="flex flex-wrap items-center gap-x-3.5 gap-y-2">
        <h2 className="heading text-[1.5rem]">
          {last ? "Done" : `${index + 1}. ${bot.steps[index]}`}
        </h2>
        {!last && <Badge tone={stateTones[state]}>{stateWords[state]}</Badge>}
      </header>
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
            <RotateCw aria-hidden className="size-4.5" strokeWidth={1.75} />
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
  return <p className="text-soft">{children}</p>;
}

function Log({ lines, ending }: { lines: LogLine[]; ending?: LogLine }) {
  return (
    <section>
      <h3 className="mb-2 text-small font-medium text-dim">Log</h3>
      <ol className="rounded-sm border border-line text-small">
        {[...lines, ...(ending ? [ending] : [])].map((line, index) => (
          <li
            key={index}
            className={cx(
              "grid grid-cols-[4.5rem_minmax(0,1fr)] gap-3 border-t border-line px-3.5 py-2 first:border-t-0",
              line === ending ? "text-ok" : line.problem ? "text-stop" : "text-soft",
            )}
          >
            <time className="font-mono text-micro leading-[1.6] text-dim">{line.time}</time>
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
    <form
      onSubmit={submit}
      className="mt-1 rounded-md border border-[#1b627a] bg-plate p-4.5 desk:p-5.5"
    >
      <h3 className="mb-3 heading text-[1.25rem]">Fix it</h3>
      {fix.type === "field" && (
        <>
          <label htmlFor="fix-value" className="mb-1.5 block text-small font-medium text-soft">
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
            className="mb-2 h-11 w-full rounded-sm border border-edge bg-page px-3 font-medium focus-visible:border-cyan focus-visible:outline-1 focus-visible:outline-offset-0 aria-invalid:border-stop"
          />
        </>
      )}
      <p
        id="fix-hint"
        role={error ? "alert" : undefined}
        className={cx("text-small", error ? "text-stop" : "text-soft")}
      >
        {error ?? fix.hint}
      </p>
      <div className="mt-4 flex flex-wrap gap-2.5">
        <Button look="primary" type="submit">
          <RotateCw aria-hidden className="size-4.5" strokeWidth={2} />
          {fix.type === "field" ? "Save and run again" : "Run this step again"}
        </Button>
        <Button look="outline" onClick={() => fixRun(botId, true)}>
          Done by hand
        </Button>
      </div>
    </form>
  );
}
