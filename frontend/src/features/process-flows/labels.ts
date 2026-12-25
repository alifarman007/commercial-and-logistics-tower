import type { Run, StepState } from "./engine";

export const stepWords: Record<StepState, string> = {
  done: "Done",
  stopped: "Stopped, see why",
  running: "Running",
  waiting: "Waiting",
};

export const stateText: Record<StepState, string> = {
  done: "text-ok",
  stopped: "text-stop",
  running: "text-cyan",
  waiting: "text-dim",
};

/** Short status of a run: a headline and one line under it. */
export function describeRun({ bot, state, current, justFinished }: Run): [string, string] {
  const step = bot.steps[current];
  switch (state) {
    case "stopped":
      return [`Stopped at step ${current + 1}`, step ?? ""];
    case "running":
      return step ? [`Running step ${current + 1}`, step] : ["Finishing", "Almost done"];
    case "done":
      return ["Done", justFinished ? "Finished just now" : `Finished at ${bot.sample.time}`];
    case "waiting":
      return ["Not started", `Starts at ${bot.sample.time}`];
  }
}
