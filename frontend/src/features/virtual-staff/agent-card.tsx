import Link from "next/link";
import { ContainerGlyph } from "@/components/ui/container-glyph";
import type { Agent } from "@/data/agents";
import { tasks } from "@/data/tasks";
import { AgentIcon } from "./agent-icon";

const delay = (order: number) => ({ animationDelay: `${order * 32}ms` });

/** What one agent does, when it asks a person, and which tasks it looks after. */
export function AgentCard({ agent }: { agent: Agent }) {
  const own = tasks.filter((task) => task.agent === agent.id);
  return (
    <div className="flex flex-col gap-5.5">
      <AgentIcon id={agent.id} active className="size-20 animate-rise md:size-24" />
      <h2 className="animate-rise heading text-[1.625rem] md:text-[2.125rem]" style={delay(1)}>
        {agent.name}
      </h2>
      <p className="animate-rise text-lead leading-[1.4] text-soft" style={delay(2)}>
        {agent.job}
      </p>
      <ol>
        {agent.steps.map((step, index) => (
          <li
            key={step}
            style={delay(3 + index)}
            className="group/step relative flex animate-rise gap-4 pb-3.75 text-[1.0625rem] leading-[1.4]"
          >
            <span
              aria-hidden
              className="z-1 mt-1.5 size-3 shrink-0 rounded-full bg-panel inset-ring-[2.5px] inset-ring-soft group-last/step:bg-soft"
            />
            <span
              aria-hidden
              className="absolute top-4 -bottom-2 left-1.25 w-0.5 bg-line group-last/step:hidden"
            />
            {step}
          </li>
        ))}
      </ol>
      <dl
        className="grid animate-rise gap-3.5 border-t border-line pt-4.5 leading-[1.45]"
        style={delay(8)}
      >
        <div>
          <dt className="text-small text-dim">Asks a person</dt>
          <dd>{agent.asksAPerson}</dd>
        </div>
        <div>
          <dt className="text-small text-dim">Works with</dt>
          <dd>{agent.worksWith.join(", ")}</dd>
        </div>
        {own.length > 0 && (
          <div>
            <dt className="text-small text-dim">{own.length} tasks from the deck</dt>
            <dd className="mt-2 flex flex-wrap gap-1.5">
              {own.map((task) => (
                <Link
                  key={task.id}
                  href={`/work-items?task=${task.id}`}
                  title={task.name}
                  aria-label={`${task.areaName}: ${task.name}`}
                  className="group/glyph block rounded-xs"
                >
                  <ContainerGlyph kind={task.kind} className="w-9.5" />
                </Link>
              ))}
            </dd>
          </div>
        )}
      </dl>
    </div>
  );
}
