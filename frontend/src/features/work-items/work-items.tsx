"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ContainerGlyph } from "@/components/ui/container-glyph";
import { areas, taskKinds, tasks, type AreaId, type TaskKind } from "@/data/tasks";
import { cx } from "@/lib/cx";
import { prefersCalm } from "@/lib/media";
import { replaceQuery } from "@/lib/query";
import { TaskInfo } from "./task-info";

/** Every task from the deck, in its flow. A container is one task, and clicking it explains it. */
export function WorkItems() {
  const params = useSearchParams();
  const open = tasks.find((task) => task.id === params.get("task"));
  const areaId = open?.area ?? params.get("area") ?? "import";
  const area = areas.find((item) => item.id === areaId) ?? areas[0]!;
  const [kind, setKind] = useState<TaskKind | null>(null);
  const root = useRef<HTMLDivElement>(null);

  // Coming from another page with a task in the address: bring it into view.
  useEffect(() => {
    root.current
      ?.querySelector("[aria-expanded=true]")
      ?.closest("section")
      ?.scrollIntoView({ block: "center", behavior: prefersCalm() ? "auto" : "smooth" });
  }, []);

  const chooseArea = (id: AreaId) => replaceQuery({ area: id, task: null });
  const toggleTask = (id: string) =>
    replaceQuery(id === open?.id ? { area: area.id, task: null } : { area: null, task: id });

  return (
    <div ref={root}>
      <div
        role="group"
        aria-label="Department"
        className="mb-5.5 flex justify-between gap-2.5 sm:justify-start sm:gap-11"
      >
        {areas.map((item) => (
          <button
            key={item.id}
            type="button"
            aria-pressed={item.id === area.id}
            onClick={() => chooseArea(item.id)}
            className={cx(
              "relative flex items-baseline gap-[0.3em] pt-1.5 pb-3 font-display text-[clamp(1rem,4.9vw,1.75rem)] leading-tight font-bold tracking-[-0.035em] text-[#6c859a] [font-stretch:108%] transition-colors duration-250 desk:text-[2.375rem]",
              "after:absolute after:inset-x-0 after:bottom-0 after:h-0.75 after:origin-left after:scale-x-0 after:bg-cyan after:transition-transform after:duration-500 after:ease-swiss",
              "hover:text-soft aria-pressed:text-ink aria-pressed:after:scale-x-100",
            )}
          >
            {item.name}
            <sup className="top-0 font-sans text-small font-medium tracking-normal text-dim sm:text-body">
              {tasks.filter((task) => task.area === item.id).length}
            </sup>
          </button>
        ))}
      </div>

      <div role="group" aria-label="Show" className="-mx-3.5 mb-3 flex flex-wrap gap-x-2 gap-y-1">
        <FilterButton pressed={kind === null} onClick={() => setKind(null)} count={tasks.length}>
          All tasks
        </FilterButton>
        {taskKinds.map(({ id, label }) => (
          <FilterButton
            key={id}
            pressed={kind === id}
            onClick={() => setKind(kind === id ? null : id)}
            count={tasks.filter((task) => task.kind === id).length}
            glyph={<ContainerGlyph kind={id} className="w-8.5" />}
          >
            {label}
          </FilterButton>
        ))}
      </div>

      {area.flows.map((flow, flowIndex) => {
        const flowTasks = tasks.filter(
          (task) => task.area === area.id && task.flowIndex === flowIndex,
        );
        const openHere = open && flowTasks.includes(open) ? open : null;
        return (
          <section
            key={`${area.id}-${flowIndex}`}
            className="grid gap-x-9 gap-y-4.5 border-t border-line py-6.5 md:grid-cols-[minmax(12.5rem,16.25rem)_minmax(0,1fr)]"
          >
            <header>
              <h2 className="mb-1.75 heading text-[1.3125rem]">{flow.name}</h2>
              <p className="max-w-[34ch] text-small text-dim">{flow.summary}</p>
            </header>

            <ol className="flex flex-wrap content-start gap-y-4.5">
              {flowTasks.map((task, index) => {
                const expanded = task.id === open?.id;
                const last = index === flowTasks.length - 1;
                return (
                  <li
                    key={task.id}
                    className={cx(
                      "relative w-1/2 animate-rise min-[480px]:w-29.5",
                      // the line to the next task
                      !last &&
                        "before:absolute before:top-4.25 before:right-1.75 before:left-16.75 before:h-0.5 before:bg-line",
                    )}
                    style={{ animationDelay: `${Math.min(flowIndex * 40 + index * 16, 600)}ms` }}
                  >
                    <button
                      type="button"
                      aria-expanded={expanded}
                      onClick={() => toggleTask(task.id)}
                      className={cx(
                        "group flex w-full flex-col gap-2.5 rounded-md py-1 pr-3 text-left text-small leading-[1.3] transition-[color,opacity] duration-300 hover:text-white",
                        expanded ? "font-semibold text-white" : "text-soft",
                        kind && kind !== task.kind && "opacity-20",
                      )}
                    >
                      <ContainerGlyph
                        kind={task.kind}
                        selected={expanded}
                        className="relative w-15 transition-transform duration-350 ease-swiss group-hover:-translate-y-1"
                      />
                      {task.name}
                    </button>
                  </li>
                );
              })}
            </ol>

            {openHere && <TaskInfo task={openHere} />}
          </section>
        );
      })}
    </div>
  );
}

function FilterButton({
  pressed,
  onClick,
  count,
  glyph,
  children,
}: {
  pressed: boolean;
  onClick: () => void;
  count: number;
  glyph?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className="flex min-h-11 items-center gap-2.75 rounded-md px-3.5 text-small text-soft transition-colors hover:text-white aria-pressed:bg-raised aria-pressed:text-white"
    >
      {glyph}
      <span>
        <b className="font-[650] text-ink tabular-nums">{count}</b> {children}
      </span>
    </button>
  );
}
