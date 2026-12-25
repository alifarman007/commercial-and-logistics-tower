"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef } from "react";
import { Badge } from "@/components/ui/badge";
import { PageHeader } from "@/components/ui/page-header";
import { isWide, prefersCalm } from "@/lib/media";
import { replaceQuery } from "@/lib/query";
import { BotRing } from "./bot-ring";
import { playRuns, stopFollowing, useRun } from "./engine";
import { stateTones, stateWords } from "./labels";
import { StepDetail } from "./step-detail";
import { StepList } from "./step-list";

/** One bot: the ring of steps, and next to it the list or the chosen step. */
export function BotDetail({ botId }: { botId: string }) {
  const run = useRun(botId);
  const { bot, current, following, state } = run;
  const params = useSearchParams();
  const step = Number(params.get("step"));
  const selected =
    Number.isInteger(step) && step >= 1 && step <= bot.steps.length + 1 ? step - 1 : null;

  const pane = useRef<HTMLDivElement>(null);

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

  return (
    <div className="page-x pt-5 pb-30 desk:pt-7 desk:pb-12">
      <Link
        href="/process-flows"
        className="mb-3 inline-flex min-h-9 items-center gap-2 text-dim transition-colors hover:text-cyan"
      >
        <ArrowLeft aria-hidden strokeWidth={1.75} className="size-4.5" />
        Process flows
      </Link>
      <PageHeader
        title={bot.name}
        badge={<Badge tone={stateTones[state]}>{stateWords[state]}</Badge>}
      >
        {bot.where}, {bot.reference}
      </PageHeader>

      <div className="grid grid-cols-1 card md:grid-cols-2">
        <div className="p-5 desk:p-8">
          <BotRing
            run={run}
            selected={selected}
            onSelect={(index) => select(index === selected ? null : index)}
          />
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
