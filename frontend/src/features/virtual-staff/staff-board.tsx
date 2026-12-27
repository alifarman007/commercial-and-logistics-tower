"use client";

import { useSearchParams } from "next/navigation";
import { useRef } from "react";
import { agentGroups, agents } from "@/data/agents";
import { cx } from "@/lib/cx";
import { prefersCalm } from "@/lib/media";
import { replaceQuery } from "@/lib/query";
import { AgentCard } from "./agent-card";
import { AgentIcon } from "./agent-icon";

/** The 14 agents by team, and the chosen one in detail. */
export function StaffBoard() {
  const params = useSearchParams();
  const chosen = agents.find((agent) => agent.id === params.get("agent")) ?? agents[0]!;
  const card = useRef<HTMLElement>(null);

  const choose = (id: string) => {
    replaceQuery({ agent: id });
    // On a phone the card is above the list, so go back up to it.
    if ((card.current?.getBoundingClientRect().bottom ?? 0) < 200) {
      card.current?.scrollIntoView({ behavior: prefersCalm() ? "auto" : "smooth" });
    }
  };

  return (
    <div className="grid items-start gap-x-13 gap-y-8 min-[760px]:grid-cols-[minmax(0,1fr)_minmax(20rem,1fr)] desk:grid-cols-[minmax(0,1.15fr)_minmax(22.5rem,1fr)]">
      <div className="max-[759px]:order-1">
        {agentGroups.map((group) => (
          <section
            key={group}
            className="grid gap-x-3.5 gap-y-1 border-t border-line py-5 desk:grid-cols-[5.25rem_minmax(0,1fr)]"
          >
            <h2 className="pt-1.5 text-small font-medium text-dim">{group}</h2>
            <ul className="grid grid-cols-3 gap-x-2 gap-y-2.5 min-[520px]:grid-cols-4 min-[760px]:grid-cols-2 desk:grid-cols-4">
              {agents.map((agent, index) =>
                agent.group !== group ? null : (
                  <li
                    key={agent.id}
                    className="animate-rise"
                    style={{ animationDelay: `${index * 26}ms` }}
                  >
                    <button
                      type="button"
                      aria-pressed={agent === chosen}
                      onClick={() => choose(agent.id)}
                      className={cx(
                        "group flex w-full flex-col items-center gap-2 rounded-lg px-1 pt-3 pb-2.5 text-center text-small leading-tight transition-colors duration-250 hover:text-bright",
                        agent === chosen ? "bg-raised font-semibold text-bright" : "text-soft",
                      )}
                    >
                      <AgentIcon
                        id={agent.id}
                        active={agent === chosen}
                        className="size-14 desk:size-17"
                      />
                      {agent.shortName}
                    </button>
                  </li>
                ),
              )}
            </ul>
          </section>
        ))}
      </div>

      <article
        ref={card}
        aria-live="polite"
        className="scroll-mt-20 rounded-xl bg-panel p-5.5 min-[760px]:sticky min-[760px]:top-21 md:p-9.5 desk:top-6"
      >
        <AgentCard key={chosen.id} agent={chosen} />
      </article>
    </div>
  );
}
