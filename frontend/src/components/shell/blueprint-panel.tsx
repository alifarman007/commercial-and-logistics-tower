"use client";

import { ArrowRightIcon, HandPalmIcon, XIcon } from "@phosphor-icons/react";
import Link from "next/link";
import { createContext, useContext, useRef, type ReactNode } from "react";
import { agents } from "@/data/agents";
import { controls, processes, rollout } from "@/data/blueprint";
import { areas, tasks } from "@/data/tasks";
import { prefersCalm } from "@/lib/media";

const BlueprintContext = createContext<() => void>(() => {});

/** Returns a function that opens the blueprint. */
export const useBlueprint = () => useContext(BlueprintContext);

const LAST_WEEK = 40;
const row = "border-b border-line py-3.5";

export function BlueprintProvider({ children }: { children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);

  const open = () => {
    dialog.current?.showModal();
    if (dialog.current) dialog.current.scrollTop = 0;
  };
  const close = () => {
    const element = dialog.current;
    if (!element?.open) return;
    if (prefersCalm()) return element.close();
    element.animate([{ transform: "none" }, { transform: "translateX(100%)" }], {
      duration: 300,
      easing: "cubic-bezier(.5,0,.75,0)",
    }).onfinish = () => element.close();
  };

  return (
    <BlueprintContext value={open}>
      {children}
      <dialog
        ref={dialog}
        aria-labelledby="blueprint-title"
        onCancel={(event) => {
          event.preventDefault();
          close();
        }}
        onClick={(event) => {
          if (event.target === event.currentTarget) close(); // the dark area outside
        }}
        className="mr-0 ml-auto h-dvh max-h-none w-[min(37.5rem,100vw)] max-w-none overflow-y-auto bg-panel text-ink shadow-[-1px_0_var(--color-line),-40px_0_80px_var(--color-shade)] transition-transform duration-600 ease-swiss backdrop:bg-[#040a18a6] backdrop:transition-opacity backdrop:duration-400 open:translate-x-0 starting:open:translate-x-full starting:open:backdrop:opacity-0"
      >
        <div className="flex flex-col gap-10 px-[clamp(1.25rem,5vw,2.75rem)] pt-6.5 pb-14">
          <header className="flex items-start justify-between gap-4">
            <div>
              <h2 id="blueprint-title" className="heading text-[clamp(1.75rem,6vw,2.5rem)]">
                Workforce blueprint
              </h2>
              <p className="mt-2 text-small text-dim">
                How the {agents.length} agents will work, and when they start.
              </p>
            </div>
            <button
              type="button"
              aria-label="Close"
              onClick={close}
              className="grid size-11 shrink-0 place-items-center rounded-md text-soft inset-ring inset-ring-line transition hover:text-bright hover:inset-ring-cyan"
            >
              <XIcon aria-hidden className="size-5" strokeWidth={1.75} />
            </button>
          </header>

          <section>
            <h3 className="mb-1.5 heading text-[1.375rem]">Processes</h3>
            {processes.map(({ area, name }) => (
              <Link
                key={area}
                href={`/work-items?area=${area}`}
                onClick={close}
                className="flex min-h-16.5 items-center justify-between gap-4 border-b border-line py-2.5 transition-[color,padding] duration-300 ease-swiss hover:pl-2 hover:text-cyan"
              >
                <Text
                  name={name}
                  detail={`${areas.find((item) => item.id === area)?.flows.length} flows, ${tasks.filter((task) => task.area === area).length} tasks`}
                />
                <ArrowRightIcon aria-hidden className="size-5 shrink-0" strokeWidth={1.75} />
              </Link>
            ))}
          </section>

          <section>
            <h3 className="mb-1.5 heading text-[1.375rem]">Controls</h3>
            <p className="text-small text-dim">How far an agent may go depends on the work.</p>
            {controls.map(({ level, name, detail }) => (
              <div
                key={name}
                className={`grid grid-cols-[3.25rem_minmax(0,1fr)] items-center gap-4 ${row}`}
              >
                {level === 0 ? (
                  <HandPalmIcon
                    aria-hidden
                    className="mx-auto size-6.5 text-cyan"
                    strokeWidth={1.75}
                  />
                ) : (
                  <LevelBars level={level} />
                )}
                <Text name={name} detail={detail} />
              </div>
            ))}
          </section>

          <section>
            <h3 className="mb-1.5 heading text-[1.375rem]">Rollout</h3>
            <p className="text-small text-dim">A first estimate, in weeks.</p>
            {rollout.map(({ name, from, to, detail }) => (
              <div key={name} className={row}>
                <div className="flex items-baseline justify-between gap-4">
                  <b className="text-[1.0625rem] font-semibold">{name}</b>
                  <span className="shrink-0 text-small text-soft tabular-nums">
                    {to === null ? `After week ${from}` : `Week ${from} to ${to}`}
                  </span>
                </div>
                <p className="text-small text-dim">{detail}</p>
                <div aria-hidden className="relative mt-3 h-2 rounded-xs bg-raised">
                  <span
                    className="absolute inset-y-0 rounded-xs bg-cyan"
                    style={{
                      left: `${(from / LAST_WEEK) * 100}%`,
                      width: `${(((to ?? LAST_WEEK) - from) / LAST_WEEK) * 100}%`,
                    }}
                  />
                </div>
              </div>
            ))}
          </section>
        </div>
      </dialog>
    </BlueprintContext>
  );
}

function Text({ name, detail }: { name: string; detail: string }) {
  return (
    <span className="block">
      <b className="block text-[1.0625rem] leading-[1.35] font-semibold">{name}</b>
      <span className="block text-small text-dim">{detail}</span>
    </span>
  );
}

function LevelBars({ level }: { level: number }) {
  return (
    <svg viewBox="0 0 52 24" aria-hidden className="h-6 w-13">
      {[0, 1, 2, 3].map((bar) => (
        <rect
          key={bar}
          x={bar * 13}
          y={18 - bar * 6}
          width="9"
          height={6 + bar * 6}
          rx="1.5"
          className={bar < level ? "fill-cyan" : "fill-edge/45"}
        />
      ))}
    </svg>
  );
}
