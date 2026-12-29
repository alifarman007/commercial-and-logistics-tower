import Link from "next/link";
import type { Route } from "next";
import { nodes, indexOf } from "./graph";
import { describe, planOf, type Known } from "./ask";
import type { Tree } from "./layout";
import { tasks } from "@/data/tasks";
import { cx } from "@/lib/cx";

const words = { stopped: "Stopped", running: "Running", done: "Done today", waiting: "Waiting" };
const tones = { stopped: "text-stop", running: "text-cyan", done: "text-ok", waiting: "text-dim" };

/** The words on an open agent: its flows as cards, its tasks as rows. The lines are on the canvas. */
export function AgentTree({ tree, known }: { tree: Tree; known: Known }) {
  return (
    <ul className="absolute inset-0">
      {tree.cards.map((card, order) => {
        const flow = nodes[indexOf.get(card.id)!]!;
        const rows = tree.rows.filter(
          (row) => nodes[nodes[indexOf.get(row.id)!]!.parent]!.id === card.id,
        );
        return (
          <li key={card.id}>
            <div
              className="absolute -translate-y-1/2"
              style={{ left: card.x, top: card.y, width: card.width }}
            >
              <p
                title={describe(card.id, known)?.note}
                className={cx(
                  "flex animate-rise items-center text-small leading-tight font-[620]",
                  !tree.narrow && "ask-panel rounded-xl! px-3.5",
                )}
                style={{ height: card.height, animationDelay: `${380 + order * 55}ms` }}
              >
                {flow.name}
              </p>
            </div>
            <ul>
              {rows.map((row, place) => (
                <TaskRow
                  key={row.id}
                  row={row}
                  narrow={tree.narrow}
                  delay={520 + order * 55 + place * 35}
                  known={known}
                />
              ))}
            </ul>
          </li>
        );
      })}
    </ul>
  );
}

function TaskRow({
  row,
  narrow,
  delay,
  known,
}: {
  row: Tree["rows"][number];
  narrow: boolean;
  delay: number;
  known: Known;
}) {
  const task = tasks.find((item) => item.id === row.id)!;
  const run = known.runs.find((item) => item.bot.task === task.id);
  const href = (
    run
      ? `/process-flows/${run.bot.id}${run.state === "stopped" ? `?step=${run.current + 1}` : ""}`
      : `/work-items?task=${task.id}`
  ) as Route;
  return (
    <li
      className="absolute right-3 -translate-y-1/2"
      style={{ left: `calc(${row.x}px + 1.25rem)`, top: row.y }}
    >
      <Link
        href={href}
        className={cx(
          "group flex w-fit max-w-full animate-rise items-baseline gap-2.5 rounded-md py-1 pr-2",
          narrow && "w-full justify-between",
        )}
        style={{ animationDelay: `${delay}ms` }}
      >
        <span
          className={cx(
            "text-small transition-colors group-hover:text-cyan",
            narrow ? "truncate" : "shrink-0",
          )}
        >
          {task.name}
        </span>
        <span
          className={cx(
            "text-micro",
            narrow ? "shrink-0" : "truncate",
            run ? cx("font-[620]", tones[run.state]) : "text-dim",
          )}
        >
          {run ? words[run.state] : narrow ? planOf(task).split(",")[0] : planOf(task)}
        </span>
      </Link>
    </li>
  );
}
