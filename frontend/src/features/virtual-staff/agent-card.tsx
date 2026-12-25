import Link from "next/link";
import type { Agent } from "@/data/agents";
import { tasks } from "@/data/tasks";
import { AgentIcon } from "./agent-icon";

/** What one agent does, when it asks a person, and which tasks it looks after. */
export function AgentCard({ agent }: { agent: Agent }) {
  const own = tasks.filter((task) => task.agent === agent.id);
  return (
    <>
      <header className="flex items-center gap-4 border-b border-line p-5 desk:px-7 desk:py-6">
        <AgentIcon id={agent.id} active className="size-15 animate-rise" />
        <div className="min-w-0 animate-slide">
          <h2 className="heading text-[1.25rem] sm:text-[1.625rem]">{agent.name}</h2>
          <p className="mt-0.5 text-small text-dim">
            {agent.group}, {agent.code}
          </p>
        </div>
      </header>
      <div className="grid gap-6 p-5 desk:px-7 desk:py-6">
        <p className="text-lead">{agent.job}</p>
        <Block name="How it works">
          <ol>
            {agent.steps.map((step, index) => (
              <li
                key={step}
                className="group relative flex animate-rise items-center gap-3.5 pb-2.5 last:pb-0"
                style={{ animationDelay: `${60 + index * 35}ms` }}
              >
                {/* the line to the next step */}
                <span
                  aria-hidden
                  className="absolute top-6.5 bottom-0 left-3.25 w-px bg-edge/60 group-last:hidden"
                />
                <span className="grid size-6.5 shrink-0 place-items-center rounded-full border border-edge text-micro font-semibold text-soft tabular-nums">
                  {index + 1}
                </span>
                {step}
              </li>
            ))}
          </ol>
        </Block>
        <Block name="Asks a person">
          <p className="first-letter:uppercase">{agent.asksAPerson}</p>
        </Block>
        <Block name="Works with">{agent.worksWith.join(", ")}</Block>
        {own.length > 0 && (
          <Block name={`Looks after ${own.length} tasks`}>
            <ul className="grid gap-x-8 gap-y-1.5 sm:grid-cols-2">
              {own.map((task) => (
                <li key={task.id}>
                  <Link
                    href={`/work-items?task=${task.id}`}
                    className="text-soft underline-offset-4 hover:text-cyan hover:underline"
                  >
                    {task.name}
                  </Link>
                </li>
              ))}
            </ul>
          </Block>
        )}
      </div>
    </>
  );
}

function Block({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 text-small font-medium text-dim">{name}</h3>
      {children}
    </section>
  );
}
