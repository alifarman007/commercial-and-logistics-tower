"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ContainerGlyph } from "@/components/ui/container-glyph";
import { areas, taskKinds, tasks, type AreaId, type TaskKind } from "@/data/tasks";
import { cx } from "@/lib/cx";
import { replaceQuery } from "@/lib/query";
import { plans } from "./plan";
import { TaskRow } from "./task-row";

const cell = "px-4 py-2.5 font-medium max-sm:px-3";

/** Every task from the deck in one table, grouped by flow. A row opens to explain the task. */
export function WorkItems() {
  const params = useSearchParams();
  const open = tasks.find((task) => task.id === params.get("task"));
  const areaId = open?.area ?? params.get("area") ?? "import";
  const area = areas.find((item) => item.id === areaId) ?? areas[0]!;
  const [kind, setKind] = useState<TaskKind | null>(null);
  const root = useRef<HTMLDivElement>(null);

  // Coming from another page with a task in the address: bring it into view.
  useEffect(() => {
    root.current?.querySelector("[aria-expanded=true]")?.scrollIntoView({ block: "center" });
  }, []);

  const inArea = tasks.filter((task) => task.area === area.id);
  const flows = area.flows
    .map((flow, index) => ({
      ...flow,
      tasks: inArea.filter((task) => task.flowIndex === index && (!kind || task.kind === kind)),
    }))
    .filter((flow) => flow.tasks.length > 0);

  const chooseArea = (id: AreaId) => {
    setKind(null);
    replaceQuery({ area: id, task: null });
  };
  const toggleTask = (id: string) =>
    replaceQuery(id === open?.id ? { area: area.id, task: null } : { area: null, task: id });

  return (
    <div ref={root}>
      <div
        role="group"
        aria-label="Department"
        className="flex gap-7 border-b border-line whitespace-nowrap max-sm:gap-4"
      >
        {areas.map((item) => (
          <button
            key={item.id}
            type="button"
            aria-pressed={item.id === area.id}
            onClick={() => chooseArea(item.id)}
            className="-mb-px border-b-2 border-transparent pt-1 pb-3 heading text-[1.0625rem] text-dim transition-colors hover:text-ink aria-pressed:border-cyan aria-pressed:text-ink sm:text-[1.25rem]"
          >
            {item.name}{" "}
            <span className="ml-0.5 font-mono text-micro font-normal tracking-normal text-dim max-[359px]:hidden">
              {tasks.filter((task) => task.area === item.id).length}
            </span>
          </button>
        ))}
      </div>

      <div role="group" aria-label="Show" className="flex flex-wrap gap-1.5 py-3.5">
        <Filter pressed={kind === null} onClick={() => setKind(null)} count={inArea.length}>
          All
        </Filter>
        {taskKinds.map(({ id }) => (
          <Filter
            key={id}
            pressed={kind === id}
            onClick={() => setKind(kind === id ? null : id)}
            count={inArea.filter((task) => task.kind === id).length}
          >
            <ContainerGlyph kind={id} />
            {plans[id]}
          </Filter>
        ))}
      </div>

      <div className="overflow-clip card">
        {/* Under 900px each row becomes a small grid with the task and its plan. */}
        <table className="w-full table-fixed border-collapse text-left max-md:block">
          <thead className="font-mono text-micro text-dim max-md:sr-only">
            <tr>
              <th className={cx(cell, "w-auto")}>Task</th>
              <th className={cx(cell, "w-[15%]")}>Today</th>
              <th className={cx(cell, "w-[17%]")}>Plan</th>
              <th className={cx(cell, "w-[20%]")}>Looked after by</th>
              <th className={cx(cell, "w-20 text-right")}>FTE</th>
              <th className="w-12">
                <span className="sr-only">Details</span>
              </th>
            </tr>
          </thead>
          {flows.map((flow) => (
            <tbody key={`${area.id}-${flow.name}`} className="max-md:block">
              <tr className="border-y border-line bg-raised max-md:block max-md:border-b-0">
                <th
                  scope="rowgroup"
                  colSpan={6}
                  className="px-4 py-3 font-normal max-md:block max-sm:px-3"
                >
                  <span className="heading text-[1.0625rem]">{flow.name}</span>
                  <span className="ml-3 text-small text-dim max-md:ml-0 max-md:block">
                    {flow.summary}
                  </span>
                </th>
              </tr>
              {flow.tasks.map((task) => (
                <TaskRow
                  key={task.id}
                  task={task}
                  open={task.id === open?.id}
                  onToggle={() => toggleTask(task.id)}
                />
              ))}
            </tbody>
          ))}
        </table>
        {flows.length === 0 && (
          <p className="border-t border-line px-4 py-8 text-dim">
            No tasks in {area.name} with this status.
          </p>
        )}
      </div>
    </div>
  );
}

function Filter({
  pressed,
  onClick,
  count,
  children,
}: {
  pressed: boolean;
  onClick: () => void;
  count: number;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className="flex min-h-9 items-center gap-2 rounded-sm border border-line px-3 text-small text-soft transition-colors hover:border-edge hover:text-ink aria-pressed:border-[#1b627a] aria-pressed:bg-plate aria-pressed:text-cyan"
    >
      {children} <span className="font-mono text-micro opacity-75">{count}</span>
    </button>
  );
}
