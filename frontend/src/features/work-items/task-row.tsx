import { ChevronDown } from "lucide-react";
import Link from "next/link";
import { ContainerGlyph } from "@/components/ui/container-glyph";
import { agents } from "@/data/agents";
import { botsByTask } from "@/data/bots";
import type { TaskWithContext } from "@/data/tasks";
import { cx } from "@/lib/cx";
import { plans, today, whatChanges } from "./plan";

const cell = "px-4 py-3 align-middle max-sm:px-3";
const link = "text-cyan underline-offset-4 hover:underline";

/** One task. The whole row opens the details, and the button does the same for the keyboard. */
export function TaskRow({
  task,
  open,
  onToggle,
}: {
  task: TaskWithContext;
  open: boolean;
  onToggle: () => void;
}) {
  const agent = agents.find((item) => item.id === task.agent);
  const bot = botsByTask.get(task.id);
  const fte = task.fte === null ? "–" : task.fte.toFixed(2);

  return (
    <>
      <tr
        onClick={onToggle}
        className={cx(
          "cursor-pointer border-t border-line transition-colors max-md:grid max-md:grid-cols-[minmax(0,1fr)_13rem_2.25rem] max-md:items-center max-sm:grid-cols-[minmax(0,1fr)_2.25rem]",
          open ? "bg-hover" : "hover:bg-hover",
        )}
      >
        <td className={cell}>
          <button
            type="button"
            aria-expanded={open}
            onClick={(event) => {
              event.stopPropagation(); // the row would close it again
              onToggle();
            }}
            className="flex gap-3 text-left font-medium"
          >
            <span className="w-5 shrink-0 text-dim tabular-nums">{task.number}</span>
            {task.name}
          </button>
        </td>
        <td className={cx(cell, "text-soft max-md:hidden")}>{today[task.status]}</td>
        <td
          className={cx(
            cell,
            "max-sm:order-1 max-sm:pt-0 max-sm:pl-11 max-sm:text-small max-sm:text-soft",
          )}
        >
          <span className="flex items-center gap-2.5">
            <ContainerGlyph kind={task.kind} />
            {plans[task.kind]}
          </span>
        </td>
        <td className={cx(cell, "text-soft max-md:hidden")}>{agent?.shortName}</td>
        <td className={cx(cell, "text-right text-soft tabular-nums max-md:hidden")}>{fte}</td>
        <td className="pr-4 max-sm:pr-3">
          <ChevronDown
            aria-hidden
            strokeWidth={1.75}
            className={cx(
              "ml-auto size-4.5 text-dim transition-transform duration-200",
              open && "rotate-180",
            )}
          />
        </td>
      </tr>

      {open && (
        <tr className="bg-hover max-md:block">
          <td colSpan={6} className="px-4 pt-1 pb-5 max-md:block max-sm:px-3">
            <dl className="grid animate-rise gap-x-10 gap-y-4 sm:grid-cols-2 sm:pl-8 md:grid-cols-[1.4fr_1.2fr_1fr]">
              <Fact name="In the workflow deck">{task.deckName}</Fact>
              <Fact name="What changes">
                {whatChanges(task)}
                {task.kind !== "ending" && task.note && (
                  <span className="block text-dim">{task.note}</span>
                )}
                {bot && (
                  <Link href={`/process-flows/${bot.id}`} className={cx(link, "mt-1 block")}>
                    Open the {bot.name} bot
                  </Link>
                )}
              </Fact>
              {agent && (
                <Fact name="Looked after by">
                  <Link href={`/virtual-staff?agent=${agent.id}`} className={link}>
                    {agent.name}
                  </Link>
                  <span className="block text-dim md:hidden">
                    Today: {today[task.status]}, {fte} FTE
                  </span>
                </Fact>
              )}
            </dl>
          </td>
        </tr>
      )}
    </>
  );
}

function Fact({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="mb-1 text-small text-dim">{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}
