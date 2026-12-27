"use client";

import { BellIcon } from "@phosphor-icons/react";
import Link from "next/link";
import { useRuns } from "@/features/process-flows/engine";
import { Popover } from "./popover";

/**
 * Lists the bots that have stopped. The count goes down when one is fixed.
 * Not shown for now. To bring it back, put <Notifications /> in top-bar.tsx or sidebar.tsx.
 */
export function Notifications() {
  const stopped = useRuns().filter((run) => run.state === "stopped");
  const count = stopped.length;

  return (
    <Popover
      label={count ? `Notifications, ${count} new` : "Notifications, none new"}
      trigger={
        <>
          <BellIcon
            key={`bell-${count}`}
            aria-hidden
            strokeWidth={1.75}
            className="size-5 origin-[50%_12%] animate-ring-bell"
          />
          {count > 0 && (
            <span
              key={count}
              className="absolute top-0 right-0 min-w-5.25 animate-pop rounded-full bg-stop px-1.5 text-center text-micro leading-[1.6] font-[680] text-on-stop sm:-top-1.75 sm:-right-1.75"
            >
              {count}
            </span>
          )}
        </>
      }
    >
      {(close) =>
        count === 0 ? (
          <>
            <h2 className="px-3 py-2 font-[620]">Nothing needs you</h2>
            <p className="px-3 pt-1 pb-2.5 text-small text-soft">
              When a bot stops, it shows up here.
            </p>
          </>
        ) : (
          <>
            <h2 className="px-3 py-2 font-[620]">
              {count === 1 ? "1 bot needs you" : `${count} bots need you`}
            </h2>
            {stopped.map(({ bot, current }) => (
              <Link
                key={bot.id}
                href={`/process-flows/${bot.id}?step=${current + 1}`}
                onClick={close}
                className="grid grid-cols-[2.125rem_minmax(0,1fr)] items-center gap-3 rounded-md px-3 py-2.5 transition-colors hover:bg-hover"
              >
                <span className="grid size-8.5 place-items-center rounded-full bg-stop text-small font-bold text-on-stop">
                  {current + 1}
                </span>
                <span>
                  <b className="block leading-[1.3] font-[620]">{bot.name} stopped</b>
                  <small className="block text-small text-dim">
                    Step {current + 1}, {bot.steps[current]?.toLowerCase()}
                  </small>
                </span>
              </Link>
            ))}
          </>
        )
      }
    </Popover>
  );
}
