"use client";

import { ArrowRightIcon, ArrowUpIcon, MagnifyingGlassIcon, XIcon } from "@phosphor-icons/react";
import Link from "next/link";
import { useRef } from "react";
import type { AgentId } from "@/data/agents";
import { cx } from "@/lib/cx";
import { suggestions, type Answer, type AnswerItem, type Tone } from "./ask";

export type Count = { id: string; label: string; short: string; count: number; tone: Tone };

const dots: Record<Tone, string> = {
  stop: "bg-stop",
  live: "bg-cyan",
  ok: "bg-ok",
  plan: "bg-planned",
  quiet: "bg-transparent inset-ring-[1.5px] inset-ring-people-edge",
};

export function ToneDot({ tone, className }: { tone: Tone; className?: string }) {
  return (
    <span aria-hidden className={cx("block size-2 shrink-0 rounded-full", dots[tone], className)} />
  );
}

type Props = {
  value: string;
  onType: (value: string) => void;
  onAsk: (value: string) => void;
  onClear: () => void;
  answer: Answer | null;
  /** A question was asked and nothing fits. */
  nothing: boolean;
  onOpenAgent: (id: AgentId) => void;
  counts: Count[];
  chosen: string | null;
  onCount: (id: string) => void;
  open: boolean;
  onOpen: (open: boolean) => void;
};

/** The question bar at the foot of Home, with the answer above it. */
export function AskBar(props: Props) {
  const { value, onType, onAsk, onClear, answer, nothing, counts, chosen, onCount, open, onOpen } =
    props;
  const input = useRef<HTMLInputElement>(null);
  const showSuggestions = open && !value && !answer;

  return (
    <div
      className="pointer-events-auto relative w-full max-w-[43rem]"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) onOpen(false);
      }}
    >
      <div className="absolute inset-x-0 bottom-full pb-2.5" aria-live="polite">
        {answer && (
          <AnswerCard
            key={answer.title}
            answer={answer}
            onClear={onClear}
            onOpenAgent={props.onOpenAgent}
          />
        )}
        {nothing && (
          <p className="ask-panel animate-rise px-4 py-3.5 text-small text-soft">
            Nothing fits yet. Try a file number, a task or a paper, such as BL.
          </p>
        )}
        {showSuggestions && (
          <ul className="flex flex-wrap justify-center gap-1.5">
            {suggestions.map((text, index) => (
              <li key={text} className="animate-rise" style={{ animationDelay: `${index * 45}ms` }}>
                <button
                  type="button"
                  onMouseDown={(event) => event.preventDefault()} // keeps the cursor in the bar
                  onClick={() => onAsk(text)}
                  className="ask-panel min-h-9 rounded-full! px-3.5 text-small text-soft transition-colors hover:text-cyan"
                >
                  {text}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="ask-panel p-1.5">
        <div role="group" aria-label="Show in the network" className="grid grid-cols-4">
          {counts.map(({ id, label, short, count, tone }) => (
            <button
              key={id}
              type="button"
              aria-pressed={chosen === id}
              onClick={() => onCount(id)}
              className={cx(
                "group flex min-w-0 flex-col gap-0.5 rounded-xl px-2 pt-2 pb-2.25 text-left transition-colors sm:px-3.5",
                chosen === id ? "bg-plate" : "hover:bg-hover",
              )}
            >
              <span className="flex items-center gap-1.75">
                <ToneDot tone={tone} />
                <span className="text-lead leading-none font-[620] tabular-nums">{count}</span>
              </span>
              <span className="truncate text-micro text-dim group-aria-pressed:text-soft">
                <span className="sm:hidden">{short}</span>
                <span className="max-sm:hidden">{label}</span>
              </span>
            </button>
          ))}
        </div>
        <form
          role="search"
          onSubmit={(event) => {
            event.preventDefault();
            onAsk(value);
          }}
          className="mt-1 flex h-13 items-center gap-2.5 rounded-xl bg-raised pr-1.75 pl-4 inset-ring-[1.5px] inset-ring-transparent transition-shadow focus-within:inset-ring-cyan"
        >
          <MagnifyingGlassIcon aria-hidden className="size-5 shrink-0 text-dim" />
          <input
            ref={input}
            value={value}
            onChange={(event) => onType(event.target.value)}
            onFocus={() => onOpen(true)}
            aria-label="Ask about a file, a task or a bot"
            placeholder="Ask about a file, a task or a bot"
            autoComplete="off"
            enterKeyHint="search"
            className="min-w-0 flex-1 bg-transparent text-[max(1rem,13px)] outline-none placeholder:text-dim max-md:text-[16px]"
          />
          {(value || answer) && (
            <button
              type="button"
              aria-label="Clear"
              onClick={() => {
                onClear();
                input.current?.focus();
              }}
              className="grid size-9 place-items-center rounded-lg text-dim transition-colors hover:text-bright"
            >
              <XIcon aria-hidden weight="bold" className="size-4" />
            </button>
          )}
          <button
            type="submit"
            aria-label="Ask"
            className="grid size-9.5 shrink-0 place-items-center rounded-lg bg-cyan text-on-cyan transition duration-200 hover:bg-cyan-light active:scale-95"
          >
            <ArrowUpIcon aria-hidden weight="bold" className="size-4.5" />
          </button>
        </form>
      </div>
    </div>
  );
}

function AnswerCard({
  answer,
  onClear,
  onOpenAgent,
}: {
  answer: Answer;
  onClear: () => void;
  onOpenAgent: (id: AgentId) => void;
}) {
  return (
    <section className="ask-panel animate-rise p-1.5">
      <div className="flex items-center justify-between gap-3 pt-1.5 pr-1 pb-1.5 pl-3.5">
        <h2 className="heading text-lead">{answer.title}</h2>
        <button
          type="button"
          aria-label="Close the answer"
          onClick={onClear}
          className="grid size-8 place-items-center rounded-lg text-dim transition-colors hover:text-bright"
        >
          <XIcon aria-hidden weight="bold" className="size-4" />
        </button>
      </div>
      {answer.items.length > 0 && (
        <ul>
          {answer.items.map((item, index) => (
            <li
              key={item.id}
              className="animate-rise border-t border-line"
              style={{ animationDelay: `${90 + index * 60}ms` }}
            >
              <Row item={item} onOpenAgent={onOpenAgent} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Row({ item, onOpenAgent }: { item: AnswerItem; onOpenAgent: (id: AgentId) => void }) {
  const inner = (
    <>
      <ToneDot tone={item.tone} className="mt-1.75" />
      <span className="min-w-0 flex-1">
        <b className="block text-body leading-snug font-[620]">{item.title}</b>
        <span className="block text-small text-pretty text-soft">{item.note}</span>
      </span>
      <span
        className={cx(
          "flex items-center gap-1.5 self-center text-small font-[620] whitespace-nowrap transition-transform duration-200 group-hover:translate-x-0.5",
          item.tone === "stop" ? "text-stop" : "text-cyan",
        )}
      >
        {item.link?.label ?? "Show"}
        <ArrowRightIcon aria-hidden weight="bold" className="size-3.5" />
      </span>
    </>
  );
  const look =
    "group my-1 flex w-full items-start gap-3 rounded-lg px-3.5 py-2.5 text-left transition-colors hover:bg-hover";
  return item.link ? (
    <Link href={item.link.href} className={look}>
      {inner}
    </Link>
  ) : (
    <button type="button" className={look} onClick={() => item.agent && onOpenAgent(item.agent)}>
      {inner}
    </button>
  );
}
