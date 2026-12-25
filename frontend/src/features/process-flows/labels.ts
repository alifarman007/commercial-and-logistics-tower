import type { BadgeTone } from "@/components/ui/badge";
import type { Run, RunState, StepState } from "./engine";

export const stateWords: Record<StepState, string> = {
  stopped: "Stopped",
  running: "Running",
  done: "Done",
  waiting: "Not started",
};

export const stateTones: Record<StepState, BadgeTone> = {
  stopped: "stop",
  running: "accent",
  done: "ok",
  waiting: "neutral",
};

/** In the order a person should look at them. */
export const stateOrder: RunState[] = ["stopped", "running", "done", "waiting"];

/** One line about where a run is. */
export function describeRun({ bot, state, current, justFinished }: Run) {
  const step = bot.steps[current];
  switch (state) {
    case "stopped":
    case "running":
      return step ? `Step ${current + 1}: ${step}` : "Finishing";
    case "done":
      return justFinished ? "Finished just now" : `Finished at ${bot.sample.time}`;
    case "waiting":
      return `Starts at ${bot.sample.time}`;
  }
}
