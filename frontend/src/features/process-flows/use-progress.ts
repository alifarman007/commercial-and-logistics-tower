import type { RefObject } from "react";
import { useFrame } from "@/lib/frame";
import { motionOf, type Run } from "./engine";

/** Keeps `--progress` on the element equal to the work done in the current step. */
export function useProgress(element: RefObject<HTMLElement | null>, run: Run) {
  useFrame(() => {
    element.current?.style.setProperty("--progress", motionOf(run.bot.id).progress.toFixed(3));
  }, run.state === "running");
}
