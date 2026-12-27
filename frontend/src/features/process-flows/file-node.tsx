import { CheckIcon, HourglassMediumIcon, WarningIcon } from "@phosphor-icons/react";
import type { OrderFile } from "@/data/files";
import { cx } from "@/lib/cx";

export type NodeState = "done" | "next" | OrderFile["state"];

export const nodeState = ({ at, state }: OrderFile, index: number): NodeState =>
  index < at ? "done" : index > at ? "next" : state;

/** One stage of a file. Only the stage the file is in stands out. */
export function FileNode({ state, big }: { state: NodeState; big?: boolean }) {
  const icon = big ? "size-4" : "size-3.5";
  if (state === "next") {
    return (
      <span
        className={cx(
          "block rounded-full bg-page inset-ring-2 inset-ring-edge",
          big ? "size-4" : "size-2.5",
        )}
      />
    );
  }
  if (state === "done") {
    return big ? (
      <span className="grid size-7 place-items-center rounded-full bg-ok text-on-ok">
        <CheckIcon weight="bold" className={icon} />
      </span>
    ) : (
      <span className="block size-2.5 rounded-full bg-ok" />
    );
  }
  return (
    <span
      className={cx(
        "relative grid place-items-center rounded-full",
        big ? "size-9" : "size-7.5",
        state === "stopped" && "bg-stop text-on-stop",
        state === "running" && "bg-tint text-cyan inset-ring-2 inset-ring-cyan",
        state === "waiting" && "bg-page text-dim inset-ring-2 inset-ring-edge",
      )}
    >
      {state === "stopped" && (
        <>
          <span className="absolute inset-0 animate-ping-once rounded-full ring-2 ring-stop paused:animate-none paused:opacity-0" />
          <WarningIcon weight="fill" className={cx(icon, "relative")} />
        </>
      )}
      {state === "running" && (
        <span className="size-2 animate-throb rounded-full bg-cyan paused:animate-none" />
      )}
      {state === "waiting" && <HourglassMediumIcon weight="fill" className={icon} />}
    </span>
  );
}
