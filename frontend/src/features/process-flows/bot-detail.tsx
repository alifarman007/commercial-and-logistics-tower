"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useLayoutEffect, useRef } from "react";
import { Badge } from "@/components/ui/badge";
import { PageHeader } from "@/components/ui/page-header";
import { cx } from "@/lib/cx";
import { isWide, prefersCalm } from "@/lib/media";
import { replaceQuery } from "@/lib/query";
import { BotRing, LEAD_START } from "./bot-ring";
import { playRuns, stepState, stopFollowing, useRun, type StepState } from "./engine";
import { stateTones, stateWords } from "./labels";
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
  const { bot, current, following, state } = run;
  const params = useSearchParams();
  const step = Number(params.get("step"));
  const selected =
    Number.isInteger(step) && step >= 1 && step <= bot.steps.length + 1 ? step - 1 : null;

  const ring = useRef<HTMLDivElement>(null);
  const pane = useRef<HTMLDivElement>(null);
  const lead = useRef<HTMLSpanElement>(null);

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
    const side = ring.current;
    const drawing = side?.firstElementChild;
    if (!side || !drawing) return;
    const measure = () => {
      if (!lead.current) return;
      const from = side.getBoundingClientRect();
      const box = drawing.getBoundingClientRect();
      const start = box.left - from.left + box.width * LEAD_START;
      lead.current.style.left = `${start}px`;
      lead.current.style.top = `${box.top - from.top + box.height / 2}px`;
      lead.current.style.width = `${Math.max(0, from.width - start)}px`;
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(side);
    return () => observer.disconnect();
  }, [selected]);

  return (
    <div className="page-x pt-5 pb-30 desk:pt-7 desk:pb-12">
      <Link
        href="/process-flows"
        className="group mb-3 inline-flex min-h-9 items-center gap-2 text-dim transition-colors hover:text-cyan"
      >
        <ArrowLeft
          aria-hidden
          strokeWidth={1.75}
          className="size-4.5 transition-transform duration-200 group-hover:-translate-x-0.5"
        />
        Process flows
      </Link>
      <PageHeader
        title={bot.name}
        badge={<Badge tone={stateTones[state]}>{stateWords[state]}</Badge>}
      >
        {bot.where}, {bot.reference}
      </PageHeader>

      <div className="grid grid-cols-1 card md:grid-cols-2">
        <div ref={ring} className="relative p-5 desk:p-8">
          <BotRing
            run={run}
            selected={selected}
            onSelect={(index) => select(index === selected ? null : index)}
          />
          {selected !== null && (
            <span
              key={selected}
              ref={lead}
              aria-hidden
              className={cx(
                "absolute hidden h-0.5 origin-left animate-line [animation-delay:360ms] md:block",
                leadColor[stepState(run, selected)],
              )}
            />
          )}
        </div>
        <div
          ref={pane}
          className="scroll-mb-28 border-t border-line p-5 md:border-t-0 md:border-l desk:p-8"
        >
          {selected === null ? (
            <StepList run={run} onSelect={select} />
          ) : (
            <StepDetail
              key={selected}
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
