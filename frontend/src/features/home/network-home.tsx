"use client";

import { ArrowLeftIcon, ArrowRightIcon } from "@phosphor-icons/react";
import Link from "next/link";
import type { Route } from "next";
import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { Eyebrow } from "@/components/ui/eyebrow";
import { agents, type AgentId } from "@/data/agents";
import { tasks } from "@/data/tasks";
import { playRuns, useRuns } from "@/features/process-flows/engine";
import { useFiles } from "@/features/process-flows/use-files";
import { AgentIcon } from "@/features/virtual-staff/agent-icon";
import { useDhakaTime } from "@/lib/clock";
import { cx } from "@/lib/cx";
import { useLive } from "@/lib/live";
import { useTheme } from "@/lib/theme";
import { AgentTree } from "./network/agent-tree";
import { ask, botsAnswer, describe, plansAnswer, stageAnswer, type Answer } from "./network/ask";
import { AskBar, ToneDot, type Count } from "./network/ask-bar";
import { agentsInCircle } from "./network/graph";
import type { Tree } from "./network/layout";
import { hasPlayed, startScene, type Hover, type Scene } from "./network/scene";

const agentOf = (id: AgentId) => agents.find((agent) => agent.id === id)!;
const tasksOf = (id: AgentId) => tasks.filter((task) => task.agent === id);

const barFoot = (bar: Element) => parseFloat(getComputedStyle(bar.parentElement!).paddingBottom);

/** Home: every task in one network, and a bar to ask about it. */
export function NetworkHome() {
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const header = useRef<HTMLElement>(null);
  const bar = useRef<HTMLDivElement>(null);
  const labels = useRef(new Map<string, HTMLElement>());
  const scene = useRef<Scene | null>(null);

  const theme = useTheme();
  const runs = useRuns();
  const files = useFiles();
  const known = useMemo(() => ({ runs, files }), [runs, files]);

  const [agent, setAgent] = useState<AgentId | null>(null);
  const [tree, setTree] = useState<Tree | null>(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [nothing, setNothing] = useState(false);
  const [count, setCount] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [hover, setHover] = useState<Hover | null>(null);
  const openAgent = useRef<AgentId | null>(null);

  useEffect(() => {
    const box = stage.current!;
    const heading = header.current!;
    const foot = bar.current!;
    const measure = () => {
      const own = box.getBoundingClientRect();
      const taken = [heading, foot].map((element) => {
        const { left, right, height } = element.getBoundingClientRect();
        // not its own `top`, because the bar may still be on its way up
        const top = element === foot ? own.height - barFoot(element) - height : 0;
        return { left: left - own.left, top, right: right - own.left, bottom: top + height };
      });
      return {
        width: own.width,
        height: own.height,
        rem: parseFloat(getComputedStyle(document.documentElement).fontSize),
        taken,
        floor: taken[1]!.top,
      };
    };
    const drawing = startScene({ canvas: canvas.current!, labels: labels.current, measure });
    scene.current = drawing;
    if (hasPlayed()) foot.style.animationDelay = "0.4s";
    let first = true;
    const observer = new ResizeObserver(() => {
      if (first) return void (first = false);
      if (!box.isConnected) return; // the page is closing
      drawing.resize();
      if (openAgent.current) setTree(drawing.open(openAgent.current));
    });
    observer.observe(box);
    // the heading gets its real size when the fonts are there
    void document.fonts.ready.then(() => scene.current === drawing && drawing.resize());
    const stopRuns = playRuns();
    return () => {
      observer.disconnect();
      drawing.dispose();
      stopRuns();
      scene.current = null;
    };
  }, []);

  useEffect(() => scene.current?.readColours(), [theme]);
  useEffect(() => {
    scene.current?.setBots(new Map(runs.map((run) => [run.bot.task, run.state])));
    scene.current?.setFiles(files);
  }, [runs, files]);

  function reset() {
    setAnswer(null);
    setNothing(false);
    setCount(null);
    setQuestion("");
    setAgent(null);
    setTree(null);
    openAgent.current = null;
    scene.current?.show(null);
  }

  function open(id: AgentId) {
    // The heading changes first, because the tree starts below it.
    flushSync(() => {
      setAnswer(null);
      setNothing(false);
      setCount(null);
      setQuestion("");
      setAsking(false);
      setHover(null);
      setAgent(id);
    });
    openAgent.current = id;
    setTree(scene.current?.open(id) ?? null);
    // opened from an answer, which is gone now: the keyboard goes on from the heading
    if (document.activeElement === document.body) header.current?.querySelector("button")?.focus();
  }

  function show(next: Answer | null, fly: boolean) {
    setAgent(null);
    setTree(null);
    openAgent.current = null;
    setHover(null);
    setAnswer(next);
    scene.current?.show(next?.lit ?? null, fly);
  }

  function onAsk(text: string) {
    if (!text.trim()) return;
    setQuestion(text);
    setCount(null);
    const next = ask(text, known);
    setNothing(!next);
    show(next, true);
  }

  function onType(text: string) {
    setQuestion(text);
    setNothing(false);
    setCount(null);
    if (!text) return show(null, false);
    // While someone types, the network already lights up what fits. It moves only when they ask.
    const next = text.trim().length > 2 ? ask(text, known) : null;
    if (agent || answer) show(null, false);
    scene.current?.show(next?.lit ?? null);
  }

  const onEscape = useEffectEvent((event: KeyboardEvent) => {
    if (event.key === "Escape" && !event.defaultPrevented) reset();
  });
  useEffect(() => {
    const listen = (event: KeyboardEvent) => onEscape(event);
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);

  const stopped = runs.filter((run) => run.state === "stopped").length;
  const running = runs.filter((run) => run.state === "running").length;
  const counts: Count[] = [
    {
      id: "stopped",
      label: "Need a person",
      short: "Stopped",
      count: stopped,
      tone: stopped ? "stop" : "quiet",
    },
    { id: "running", label: "Bots running", short: "Running", count: running, tone: "live" },
    {
      id: "automated",
      label: "Automated",
      short: "Automated",
      count: tasks.filter((task) => task.kind === "automated").length,
      tone: "live",
    },
    {
      id: "planned",
      label: "To automate",
      short: "Planned",
      count: tasks.filter((task) => task.kind === "planned").length,
      tone: "plan",
    },
  ];

  function onCount(id: string) {
    if (count === id) return reset();
    setQuestion("");
    setNothing(false);
    setCount(id);
    const next =
      id === "stopped" || id === "running"
        ? botsAnswer(known, id)
        : plansAnswer(id === "planned" ? "planned" : "automated");
    show(next, id !== "planned");
  }

  function pointAt(event: React.PointerEvent) {
    const box = stage.current!.getBoundingClientRect();
    return scene.current?.point(event.clientX - box.left, event.clientY - box.top) ?? null;
  }

  const under = hover && describe(hover.id, known);
  const person = agent && agentOf(agent);

  return (
    <div
      ref={stage}
      className="network-stage relative h-[calc(100dvh-3.75rem)] min-h-150 overflow-hidden max-desk:pb-20 desk:h-dvh desk:min-h-130"
    >
      <canvas
        ref={canvas}
        aria-hidden
        className={cx("absolute inset-0 size-full", under && "cursor-pointer")}
        onPointerMove={(event) => event.pointerType === "mouse" && setHover(pointAt(event))}
        onPointerLeave={() => setHover(null)}
        onClick={(event) => {
          const spot = pointAt(event as unknown as React.PointerEvent);
          const found = spot && describe(spot.id, known);
          if (spot?.id.startsWith("file-")) onAsk(`Where is file ${spot.id.slice(5)}?`);
          else if (spot?.id.startsWith("stage-")) {
            setQuestion("");
            setCount(null);
            setNothing(false);
            show(stageAnswer(Number(spot.id.slice(6)), known), true);
          } else if (found?.agent) open(found.agent);
          else if (answer || agent) reset();
        }}
      />

      <button
        type="button"
        aria-label="C & L Tower, show the whole network"
        ref={(element) => {
          if (element) labels.current.set("ctl00", element);
        }}
        onClick={reset}
        className="absolute top-0 left-0 -mt-6 -ml-6 grid size-12 place-items-center rounded-full font-display text-[0.8125rem] font-[760] tracking-[-0.03em] text-on-cyan opacity-0"
      >
        C&amp;L
      </button>
      <ul aria-label="Virtual staff">
        {agentsInCircle.map((id) => {
          const own = agentOf(id);
          const red = runs.some(
            (run) =>
              run.state === "stopped" && tasksOf(id).some((task) => task.id === run.bot.task),
          );
          return (
            <li key={id}>
              <button
                type="button"
                ref={(element) => {
                  if (element) labels.current.set(id, element);
                }}
                onClick={() => open(id)}
                aria-expanded={agent === id}
                className="group absolute top-0 left-0 -mt-5 -ml-5 size-10 rounded-full opacity-0"
              >
                <AgentIcon
                  id={id}
                  active={agent === id}
                  className="on-nav size-full rounded-full! bg-nav! text-ink! group-hover:text-cyan! desk:shadow-[0_0_0_0.25rem_var(--color-page)]"
                />
                {red && (
                  <span
                    aria-hidden
                    className="absolute -top-0.5 -right-0.5 size-3 rounded-full bg-stop ring-2 ring-page"
                  />
                )}
                <span
                  className={cx(
                    "network-label absolute top-full left-1/2 mt-1.25 -translate-x-1/2 text-center text-micro leading-[1.2] font-[620] transition-opacity duration-300 max-sm:w-19 sm:whitespace-nowrap",
                    agent === id && "opacity-0",
                  )}
                >
                  {own.shortName}
                  <span className="block font-normal text-dim max-sm:hidden">
                    {tasksOf(id).length} tasks
                    {red && <span className="sr-only">, one bot has stopped</span>}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>

      {tree && <AgentTree key={agent} tree={tree} known={known} />}

      <header
        ref={header}
        className="pointer-events-none absolute top-0 left-0 max-w-[25rem] page-x pt-5 desk:pt-11 desk:pl-10 [&_a,&_button]:pointer-events-auto"
      >
        {person ? (
          <div key={person.id} className="animate-rise">
            <button
              type="button"
              onClick={reset}
              className="mb-3 flex min-h-8 items-center gap-2 text-small font-[620] text-soft transition-colors hover:text-cyan"
            >
              <ArrowLeftIcon aria-hidden weight="bold" className="size-4" />
              Whole network
            </button>
            <h1 className="heading text-[2.125rem]">{person.shortName}</h1>
            <p className="mt-2 max-w-[30ch] text-body text-pretty text-soft max-md:hidden">
              {person.job}
            </p>
            <Link
              href={`/virtual-staff?agent=${person.id}` as Route}
              className="mt-2.5 inline-flex items-center gap-1.5 text-small font-[620] text-cyan max-md:hidden"
            >
              How it works
              <ArrowRightIcon aria-hidden weight="bold" className="size-3.5" />
            </Link>
          </div>
        ) : (
          <div className="flex flex-col gap-3.5">
            <LiveStamp />
            <h1 className="max-w-[11ch] heading text-[2.375rem] leading-[1.02]! max-md:max-w-none max-md:text-[1.625rem]">
              {stopped
                ? `${stopped} ${stopped === 1 ? "bot needs" : "bots need"} a person`
                : "All bots are fine"}
            </h1>
          </div>
        )}
      </header>

      {under && hover && !tree && (
        <div
          data-flip={hover.flip || undefined}
          className="ask-panel network-tip pointer-events-none absolute max-w-68 rounded-lg! px-3 py-2"
          style={{ left: hover.x, top: hover.y }}
        >
          <b className="flex items-center gap-2 text-small font-[620]">
            <ToneDot tone={under.tone} />
            {under.title}
          </b>
          <span className="block text-micro text-soft">{under.note}</span>
        </div>
      )}

      <div className="pointer-events-none absolute inset-x-0 bottom-0 flex justify-center px-3 pb-22 sm:pb-24 desk:px-10 desk:pb-3">
        <div ref={bar} className="ask-in flex w-full max-w-[43rem] justify-center">
          <AskBar
            value={question}
            onType={onType}
            onAsk={onAsk}
            onClear={reset}
            answer={answer}
            nothing={nothing}
            onOpenAgent={open}
            counts={counts}
            chosen={count}
            onCount={onCount}
            open={asking}
            onOpen={setAsking}
          />
        </div>
      </div>
    </div>
  );
}

function LiveStamp() {
  const now = useDhakaTime();
  const { live, pausedAt } = useLive();
  const time = live ? now : pausedAt;
  return (
    <Eyebrow className="whitespace-nowrap transition-colors duration-300 paused:text-dim">
      {live ? "Live operations" : "Paused"}
      {time && ` · ${time.minute}`}
    </Eyebrow>
  );
}
