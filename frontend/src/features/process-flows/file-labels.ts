import type { FileState } from "@/data/files";

export const fileWords: Record<FileState, string> = {
  stopped: "Needs a person",
  running: "Running",
  waiting: "Waiting",
  done: "Closed",
};

/** In the order a person should look at them. */
export const fileStates: FileState[] = ["stopped", "running", "waiting", "done"];

export const fileText: Record<FileState, string> = {
  stopped: "text-stop",
  running: "text-cyan",
  waiting: "text-soft",
  done: "text-ok",
};
