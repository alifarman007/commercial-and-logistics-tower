"use client";

import { ArrowLeftIcon } from "@phosphor-icons/react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useLayoutEffect, useRef } from "react";
import { PageTitle } from "@/components/ui/page-title";
import { files } from "@/data/files";
import { cx } from "@/lib/cx";
import { isWide, prefersCalm } from "@/lib/media";
import { replaceQuery } from "@/lib/query";
import { BotRing, LEAD_START } from "./bot-ring";
import { playRuns, stepState, stopFollowing, useRun, type StepState } from "./engine";
import { StepDetail } from "./step-detail";
import { StepList } from "./step-list";

const leadColor: Record<StepState, string> = {
  done: "bg-ok",
  stopped: "bg-stop",
  running: "bg-cyan",
  waiting: "bg-edge",
};

/** One bot: the ring of steps, and next to it the list or the chosen step. */
export function BotDetail({ botId }: { botId: string }) {
  const run = useRun(botId);
  const { bot, current, following } = run;
  const file = files.find(({ id }) => bot.reference === `file ${id}`);
  const params = useSearchParams();
  const step = Number(params.get("step"));
  const selected =
    Number.isInteger(step) && step >= 1 && step <= bot.steps.length + 1 ? step - 1 : null;

  const stage = useRef<HTMLDivElement>(null);
  const pane = useRef<HTMLDivElement>(null);
  const lead = useRef<HTMLDivElement>(null);

  const show = (index: number | null) => {
    replaceQuery({ step: index === null ? null : String(index + 1) });
    if (index !== null && !isWide()) {
      requestAnimationFrame(() =>
        pane.current?.scrollIntoView({
          block: "nearest",
          behavior: prefersCalm() ? "auto" : "smooth",
        }),
      );
    }
  };
  const select = (index: number | null) => {
    stopFollowing(botId);
    show(index);
  };

  useEffect(() => playRuns(), []);

  // After a fix, keep showing the step the bot is on.
  useEffect(() => {
    if (following) replaceQuery({ step: String(current + 1) });
  }, [following, current]);

  // The line from the chosen circle to its details.
  useLayoutEffect(() => {
    const measure = () => {
      const area = stage.current;
      const card = pane.current?.firstElementChild;
      const ring = area?.firstElementChild;
      if (!lead.current || !area || !card || !ring) return;
      const ringBox = ring.getBoundingClientRect();
      const start = ringBox.left + ringBox.width * LEAD_START;
      lead.current.style.left = `${start - area.getBoundingClientRect().left}px`;
      lead.current.style.top = `${ringBox.height / 2}px`;
      lead.current.style.width = `${Math.max(0, card.getBoundingClientRect().left - start)}px`;
    };
    measure();
    const observer = new ResizeObserver(measure);
    if (stage.current) observer.observe(stage.current);
    return () => observer.disconnect();
  }, [selected]);

  return (
    <div className="page-x pt-6 pb-30 desk:pt-7 desk:pb-12">
      <Link
        href="/process-flows"
        className="group inline-flex min-h-11 items-center gap-2.5 pr-3 font-[550] text-soft transition-colors hover:text-cyan"
      >
        <ArrowLeftIcon
          aria-hidden
          weight="bold"
          className="size-4.5 transition-transform duration-300 ease-swiss group-hover:-translate-x-1"
        />
        All bots
      </Link>
      <div className="mt-1 mb-5 flex flex-wrap items-end justify-between gap-x-10 gap-y-3.5">
        <PageTitle text={bot.name} size="detail" />
        <p className="text-dim">
          {bot.where},{" "}
          {file ? (
            <Link
              href={`/process-flows/files/${file.id}`}
              className="text-soft underline decoration-edge underline-offset-[0.3em] transition-colors hover:text-cyan hover:decoration-cyan"
            >
              {bot.reference}
            </Link>
          ) : (
            bot.reference
          )}
        </p>
      </div>

      <div ref={stage} className="relative grid gap-6 md:grid-cols-2 md:gap-0">
        <BotRing
          run={run}
          selected={selected}
          onSelect={(index) => select(index === selected ? null : index)}
        />
        {selected !== null && (
          <div
            ref={lead}
            aria-hidden
            className={cx("absolute hidden h-0.5 md:block", leadColor[stepState(run, selected)])}
          />
        )}
        <div ref={pane} className="flex scroll-mb-28 flex-col justify-center md:pl-12">
          {selected === null ? (
            <StepList run={run} onSelect={select} />
          ) : (
            <StepDetail
              run={run}
              index={selected}
              onClose={() => select(null)}
              onReplay={(index) => show(index)}
            />
          )}
        </div>
      </div>
    </div>
  );
}
