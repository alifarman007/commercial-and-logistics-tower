"use client";

import { useSearchParams } from "next/navigation";
import { useRef } from "react";
import { agentGroups, agents } from "@/data/agents";
import { tasks } from "@/data/tasks";
import { cx } from "@/lib/cx";
import { isWide } from "@/lib/media";
import { replaceQuery } from "@/lib/query";
import { AgentCard } from "./agent-card";
import { AgentIcon } from "./agent-icon";

/** The agents by team on the left, the chosen one in detail on the right. */
export function StaffBoard() {
  const params = useSearchParams();
  const chosen = agents.find((agent) => agent.id === params.get("agent")) ?? agents[0]!;
  const card = useRef<HTMLElement>(null);

  const choose = (id: string) => {
    replaceQuery({ agent: id });
    // On small screens the details are under the list.
    if (!isWide()) requestAnimationFrame(() => card.current?.scrollIntoView());
  };

  return (
    <div className="grid items-start gap-6 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <div className="overflow-hidden card">
        {agentGroups.map((group) => (
          <section key={group}>
            <h2 className="border-b border-line bg-raised px-4 py-2.5 font-mono text-micro font-medium text-dim">
              {group}
            </h2>
            <ul>
              {agents
                .filter((agent) => agent.group === group)
                .map((agent) => {
                  const count = tasks.filter((task) => task.agent === agent.id).length;
                  return (
                    <li key={agent.id} className="border-b border-line">
                      <button
                        type="button"
                        aria-pressed={agent === chosen}
                        onClick={() => choose(agent.id)}
                        className={cx(
                          "flex w-full items-center gap-3.5 border-l-3 px-4 py-3 text-left transition-colors",
                          agent === chosen
                            ? "border-cyan bg-plate"
                            : "border-transparent hover:bg-hover",
                        )}
                      >
                        <AgentIcon id={agent.id} active={agent === chosen} className="size-10.5" />
                        <span className="min-w-0 flex-1">
                          <b className="block font-semibold">{agent.shortName}</b>
                          <span className="block truncate text-small text-dim">{agent.job}</span>
                        </span>
                        <span className="shrink-0 text-small text-dim tabular-nums">
                          {count > 0 ? `${count} tasks` : "All cases"}
                        </span>
                      </button>
                    </li>
                  );
                })}
            </ul>
          </section>
        ))}
      </div>

      <article ref={card} aria-live="polite" className="scroll-mt-18 card md:sticky md:top-6">
        <AgentCard key={chosen.id} agent={chosen} />
      </article>
    </div>
  );
}
