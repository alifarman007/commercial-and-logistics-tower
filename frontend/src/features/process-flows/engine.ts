import { useSyncExternalStore } from "react";
import { bots, type Bot, type LogLine } from "@/data/bots";
import { dhakaTime } from "@/lib/clock";
import { subscribeFrame } from "@/lib/frame";
import { isLive } from "@/lib/live";
import { prefersCalm } from "@/lib/media";

// Plays the sample runs. When the backend is ready, this file is the one to replace: the pages only
// use `useRuns`, `useRun`, `motionOf`, `fixRun`, `replayFailure` and `stopFollowing`.

export type StepState = "done" | "running" | "stopped" | "waiting";
export type RunState = StepState;

/** What React draws. A new object is made only when something here changes. */
export type Run = {
  bot: Bot;
  /** The step the bot is on, from 0. `bot.steps.length` is the last circle, "Done". */
  current: number;
  state: RunState;
  /** Finished while the page was open, so there is no clock time to show. */
  justFinished: boolean;
  /** Lines added to the log when someone fixes the run. */
  addedLog: LogLine[];
  /** Someone just fixed it, so the ring turns along with the bot. */
  following: boolean;
};

/** What changes on every frame, from 0 to 1. Drawn directly, without React. */
export type Motion = {
  /** Work done in the current step. */
  progress: number;
  /** The way from the previous circle to the current one. 1 means it has arrived. */
  travel: number;
};

type Live = { motion: Motion; restartIn: number; loops: boolean };

const FIRST_STEP_SECONDS = 3.6;
const FOLLOW_STEP_SECONDS = 1.5;
const TRAVEL_SECONDS = 0.75;
const RESTART_SECONDS = 9;

function sampleRun(bot: Bot): Run {
  const { sample, steps } = bot;
  return {
    bot,
    current: "at" in sample ? sample.at : sample.state === "done" ? steps.length : 0,
    state: sample.state,
    justFinished: false,
    addedLog: [],
    following: false,
  };
}

const sampleMotion = (bot: Bot): Live => ({
  motion: { progress: bot.sample.state === "running" ? 0.35 : 0, travel: 1 },
  restartIn: 0,
  loops: bot.sample.state === "running",
});

const initialRuns: readonly Run[] = bots.map(sampleRun);
let runs = initialRuns;
const lives = new Map(bots.map((bot) => [bot.id, sampleMotion(bot)]));
const listeners = new Set<() => void>();

const liveOf = (id: string) => lives.get(id) ?? { ...sampleMotion(bots[0]!) };

function update(id: string, change: Partial<Run>) {
  runs = runs.map((run) => (run.bot.id === id ? { ...run, ...change } : run));
  listeners.forEach((notify) => notify());
}

function advance(run: Run, delta: number) {
  const { bot, current, following } = run;
  const live = liveOf(bot.id);
  const { motion } = live;
  if (!isLive() && !following) return; // paused, but a run someone just fixed goes on

  if (live.restartIn > 0) {
    live.restartIn -= delta;
    if (live.restartIn > 0) return;
    Object.assign(motion, { progress: 0, travel: 1 });
    update(bot.id, { current: 0, state: "running", justFinished: false });
    return;
  }
  if (run.state !== "running") return;

  if (motion.travel < 1) {
    motion.travel = Math.min(1, motion.travel + delta / TRAVEL_SECONDS);
    if (motion.travel === 1 && current === bot.steps.length) {
      live.restartIn = live.loops ? RESTART_SECONDS : 0;
      update(bot.id, { state: "done", justFinished: true });
    }
    return;
  }

  motion.progress += delta / (following ? FOLLOW_STEP_SECONDS : FIRST_STEP_SECONDS + current * 0.5);
  if (motion.progress >= 1) {
    Object.assign(motion, { progress: 0, travel: 0 });
    update(bot.id, { current: current + 1 });
  }
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => listeners.delete(notify);
}

/** Moves the runs while a page shows them. Call it from an effect. */
export function playRuns() {
  return subscribeFrame((_, delta) => {
    if (prefersCalm()) return;
    for (const run of runs) advance(run, delta);
  });
}

export const motionOf = (id: string): Readonly<Motion> => liveOf(id).motion;

/** State of one circle in a run. */
export function stepState(run: Run, index: number): StepState {
  if (index < run.current) return "done";
  if (index > run.current) return "waiting";
  // The last circle has no work of its own: it waits until the bot arrives, then it is done.
  if (index === run.bot.steps.length && run.state === "running") return "waiting";
  return run.state;
}

/** Starts a stopped run again from the step it stopped at, or skips that step when it was done by hand. */
export function fixRun(id: string, byHand: boolean) {
  const run = runs.find((item) => item.bot.id === id);
  if (!run || run.state !== "stopped" || run.bot.sample.state !== "stopped") return;
  const time = dhakaTime().second;
  const live = liveOf(id);
  live.loops = false;
  Object.assign(live.motion, { progress: byHand ? 0.98 : 0, travel: 1 });
  const addedLog: LogLine[] = byHand
    ? [{ time, text: "Marked as done by hand" }]
    : [
        { time, text: run.bot.sample.failure.fix.done },
        { time, text: `Started again from step ${run.current + 1}` },
      ];

  if (prefersCalm()) {
    update(id, {
      addedLog,
      state: "done",
      current: run.bot.steps.length,
      justFinished: true,
      following: true,
    });
  } else {
    update(id, { addedLog, state: "running", following: true });
  }
}

/** Puts the sample failure back, to show it again. */
export function replayFailure(id: string) {
  const bot = bots.find((item) => item.id === id);
  if (!bot) return;
  lives.set(id, sampleMotion(bot));
  update(id, sampleRun(bot));
}

/** The person picked a step themselves, so the ring stops turning along with the bot. */
export function stopFollowing(id: string) {
  if (runs.find((run) => run.bot.id === id)?.following) update(id, { following: false });
}

export function useRuns() {
  return useSyncExternalStore(
    subscribe,
    () => runs,
    () => initialRuns,
  );
}

export function useRun(id: string) {
  const run = useRuns().find((item) => item.bot.id === id);
  if (!run) throw new Error(`Unknown bot: ${id}`);
  return run;
}
