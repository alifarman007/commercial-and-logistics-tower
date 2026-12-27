"use client";

import { ArrowLeftIcon, ArrowRightIcon } from "@phosphor-icons/react";
import Link from "next/link";
import { useEffect } from "react";
import { PageTitle } from "@/components/ui/page-title";
import { agents } from "@/data/agents";
import { bots } from "@/data/bots";
import { stages } from "@/data/files";
import { cx } from "@/lib/cx";
import { playRuns } from "./engine";
import { fileText, fileWords } from "./file-labels";
import { FileNode, nodeState } from "./file-node";
import { useFiles } from "./use-files";

/** One file: every stage it went through, where it is now, and what has to happen next. */
export function FileDetail({ fileId }: { fileId: string }) {
  const file = useFiles().find(({ id }) => id === fileId)!;
  useEffect(() => playRuns(), []);

  const { buyer, order, route, at, state, now, todo, due, done } = file;
  const bot = bots.find(({ id }) => id === file.bot);
  const step = bot?.sample.state === "stopped" && state === "stopped" ? bot.sample.at + 1 : null;

  return (
    <div className="page-x pt-6 pb-30 desk:pt-7 desk:pb-14">
      <Link
        href="/process-flows/files"
        className="group inline-flex min-h-11 items-center gap-2.5 pr-3 font-[550] text-soft transition-colors hover:text-cyan"
      >
        <ArrowLeftIcon
          aria-hidden
          weight="bold"
          className="size-4.5 transition-transform duration-300 ease-swiss group-hover:-translate-x-1"
        />
        All files
      </Link>
      <div className="mt-1 mb-7 flex flex-wrap items-end justify-between gap-x-10 gap-y-3.5">
        <PageTitle text={`File ${fileId}`} size="detail" />
        <p className="text-dim">
          {buyer}, {order}
        </p>
      </div>

      <div className="grid items-start gap-6 md:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)] md:gap-10">
        <ol>
          {stages.map(({ name, group, agent: agentId, does }, index) => {
            const here = index === at;
            const agent = agents.find(({ id }) => id === agentId);
            return (
              <li
                key={name}
                className="group/stage animate-rise"
                style={{ animationDelay: `${index * 35}ms` }}
              >
                {group !== stages[index - 1]?.group && (
                  <h2 className={cx("mb-3 heading text-[1.3125rem]", index > 0 && "mt-3")}>
                    {group}
                  </h2>
                )}
                <div className="relative grid grid-cols-[2.25rem_minmax(0,1fr)_auto] gap-x-4 pb-5">
                  <span
                    aria-hidden
                    className={cx(
                      "absolute top-2 bottom-0 left-[1.0625rem] w-0.5 group-last/stage:hidden",
                      index < at ? "bg-ok" : "bg-line",
                    )}
                  />
                  <span aria-hidden className="relative grid h-9 place-items-center">
                    <FileNode state={nodeState(file, index)} big />
                  </span>
                  <div className="pt-1.5">
                    <h3 className={cx("font-[620]", index > at && "text-dim")}>{name}</h3>
                    {here && <p className="mt-0.5 text-small text-soft">{does}</p>}
                    {here && agent && (
                      <p className="mt-0.5 text-small text-dim">
                        Looked after by{" "}
                        <Link
                          href={`/virtual-staff?agent=${agent.id}`}
                          className="text-soft underline decoration-edge underline-offset-[0.3em] transition-colors hover:text-cyan hover:decoration-cyan"
                        >
                          {agent.shortName}
                        </Link>
                      </p>
                    )}
                  </div>
                  <span
                    className={cx(
                      "pt-1.75 text-right text-small tabular-nums",
                      here ? cx("font-[620]", fileText[state]) : "text-dim",
                    )}
                  >
                    {here ? fileWords[state] : done[index]}
                  </span>
                </div>
              </li>
            );
          })}
        </ol>

        <aside
          aria-live="polite"
          className="rounded-xl bg-panel p-6 inset-ring inset-ring-line max-md:order-first md:sticky md:top-20 md:p-8 desk:top-6"
        >
          <p className={cx("font-[620]", fileText[state])}>
            {todo ? "What you have to do" : state === "done" ? "Closed" : "What is happening"}
          </p>
          <h2 className="mt-2 heading text-[1.5rem] leading-[1.15]!">{now}</h2>
          {todo && <p className="mt-3 text-lead text-soft">{todo}</p>}
          {bot && (
            <Link
              href={`/process-flows/${bot.id}${step ? `?step=${step}` : ""}`}
              className={cx(
                "group mt-5 inline-flex min-h-12 items-center gap-2.5 rounded-md px-5 font-[650] transition-colors",
                step
                  ? "bg-cyan text-on-cyan hover:bg-cyan-light"
                  : "inset-ring-[1.5px] inset-ring-edge hover:text-cyan hover:inset-ring-cyan",
              )}
            >
              {step ? "Fix it" : "See the bot"}
              <ArrowRightIcon
                aria-hidden
                weight="bold"
                className="size-4.5 transition-transform duration-200 group-hover:translate-x-0.5"
              />
            </Link>
          )}
          <dl className="mt-6 grid grid-cols-[auto_minmax(0,1fr)] gap-x-6 gap-y-2.5 border-t border-line pt-5 text-small">
            {[
              ["Due", due],
              ["Buyer", buyer],
              ["Order", order],
              ["Route", route],
            ].map(
              ([name, value]) =>
                value && (
                  <div key={name} className="contents">
                    <dt className="text-dim">{name}</dt>
                    <dd>{value}</dd>
                  </div>
                ),
            )}
          </dl>
        </aside>
      </div>
    </div>
  );
}
