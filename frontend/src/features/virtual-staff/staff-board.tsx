"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useRef } from "react";
import { agentGroups, agents } from "@/data/agents";
import { cx } from "@/lib/cx";
import { prefersCalm } from "@/lib/media";
import { replaceQuery } from "@/lib/query";
import { AgentCard } from "./agent-card";
import { AgentFace } from "./agent-face";

/** The 14 agents by team, and the chosen one in detail. */
export function StaffBoard() {
  const params = useSearchParams();
  const chosen = agents.find((agent) => agent.id === params.get("agent")) ?? agents[0]!;
  const board = useRef<HTMLDivElement>(null);
  const card = useRef<HTMLElement>(null);

  useEyesOnPointer(board);

  const choose = (id: string) => {
    replaceQuery({ agent: id });
    // On a phone the card is above the list, so go back up to it.
    if ((card.current?.getBoundingClientRect().bottom ?? 0) < 200) {
      card.current?.scrollIntoView({ behavior: prefersCalm() ? "auto" : "smooth" });
    }
  };

  return (
    <div
      ref={board}
      className="grid items-start gap-x-13 gap-y-8 min-[760px]:grid-cols-[minmax(0,1fr)_minmax(20rem,1fr)] desk:grid-cols-[minmax(0,1.15fr)_minmax(22.5rem,1fr)]"
    >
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
                        "group flex w-full flex-col items-center gap-2 rounded-lg px-1 pt-3 pb-2.5 text-center text-small leading-tight transition-colors duration-250 hover:text-white",
                        agent === chosen ? "bg-raised font-semibold text-white" : "text-soft",
                      )}
                    >
                      <AgentFace
                        id={agent.id}
                        awake={agent === chosen}
                        blinkDelay={(index * 1.7) % 6}
                        className="w-16 transition-transform duration-400 ease-swiss group-hover:-translate-y-1 desk:w-21"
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

/** Every face looks at the pointer. */
function useEyesOnPointer(board: React.RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (prefersCalm()) return;
    let request = 0;
    const look = (event: PointerEvent) => {
      if (request) return;
      request = requestAnimationFrame(() => {
        request = 0;
        board.current?.querySelectorAll<SVGElement>("[data-face]").forEach((face) => {
          const box = face.getBoundingClientRect();
          const x = event.clientX - box.left - box.width / 2;
          const y = event.clientY - box.top - box.height * 0.6;
          const distance = Math.hypot(x, y) || 1;
          const strength = Math.min(1, distance / 160);
          face.style.setProperty("--eye-x", ((x / distance) * 7 * strength).toFixed(2));
          face.style.setProperty("--eye-y", ((y / distance) * 4 * strength).toFixed(2));
        });
      });
    };
    window.addEventListener("pointermove", look, { passive: true });
    return () => {
      window.removeEventListener("pointermove", look);
      cancelAnimationFrame(request);
    };
  }, [board]);
}
