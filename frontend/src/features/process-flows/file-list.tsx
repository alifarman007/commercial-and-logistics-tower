"use client";

import { CaretRightIcon, XIcon } from "@phosphor-icons/react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { stages, type FileState, type OrderFile, type StageGroup } from "@/data/files";
import { cx } from "@/lib/cx";
import { playRuns } from "./engine";
import { fileStates, fileText, fileWords } from "./file-labels";
import { FileNode, nodeState } from "./file-node";
import { useFiles } from "./use-files";

const groups: StageGroup[] = ["Import", "Export", "Closing"];
const spans: Record<StageGroup, string> = {
  Import: "col-span-4",
  Export: "col-span-3",
  Closing: "col-span-2",
};
const startsGroup = (index: number) =>
  index > 0 && stages[index]!.group !== stages[index - 1]!.group;

const row = "md:grid md:grid-cols-[8.5rem_minmax(0,1fr)_14.5rem] md:gap-x-5";
const track = "grid grid-cols-9";

/** Every file on its way from the order to the archive, like trains on one line. */
export function FileList({ stage }: { stage: number | null }) {
  const all = useFiles();
  const files = stage === null ? all : all.filter((file) => file.at === stage);
  const [only, setOnly] = useState<FileState | null>(null);
  useEffect(() => playRuns(), []);

  const shown = files
    .filter((file) => !only || file.state === only)
    .sort((a, b) => fileStates.indexOf(a.state) - fileStates.indexOf(b.state));

  return (
    <>
      <div role="group" aria-label="Show" className="mb-5 flex flex-wrap gap-2">
        <Filter pressed={only === null} onClick={() => setOnly(null)} count={files.length}>
          All files
        </Filter>
        {fileStates.map((state) => (
          <Filter
            key={state}
            pressed={only === state}
            onClick={() => setOnly(only === state ? null : state)}
            count={files.filter((file) => file.state === state).length}
          >
            {fileWords[state]}
          </Filter>
        ))}
        {stage !== null && (
          <Link
            href="/process-flows/files"
            aria-label={`Only files at ${stages[stage]!.name}. Show all stages`}
            className="flex min-h-10 items-center gap-2 rounded-full bg-plate px-4 text-small font-[620] text-cyan"
          >
            At {stages[stage]!.name}
            <XIcon aria-hidden weight="bold" className="size-3.5" />
          </Link>
        )}
      </div>

      <div className="overflow-clip rounded-xl bg-panel inset-ring inset-ring-line">
        <div aria-hidden className={cx(row, "hidden px-5 pt-4 pb-3 text-small text-dim md:grid")}>
          <span className="self-end">File</span>
          <div className={track}>
            {groups.map((group, index) => (
              <b
                key={group}
                className={cx(
                  spans[group],
                  "pb-2.5 text-center font-[620] text-ink",
                  index > 0 && "border-l border-line",
                )}
              >
                {group}
              </b>
            ))}
            {stages.map(({ name }, index) => {
              const here = files.filter((file) => file.at === index).length;
              return (
                <span
                  key={name}
                  className={cx(
                    "flex flex-col items-center justify-between gap-1 px-0.5 text-center text-micro leading-tight",
                    startsGroup(index) && "border-l border-line",
                  )}
                >
                  {name}
                  <span className={cx("font-mono", here ? "text-cyan" : "text-dim")}>{here}</span>
                </span>
              );
            })}
          </div>
          <span className="self-end">Now</span>
        </div>
        <ul>
          {shown.map((file, index) => (
            <FileRow key={file.id} file={file} order={index} />
          ))}
        </ul>
        {shown.length === 0 && (
          <p className="border-t border-line px-5 py-8 text-dim">No files here right now.</p>
        )}
      </div>
    </>
  );
}

function FileRow({ file, order }: { file: OrderFile; order: number }) {
  const { id, buyer, order: po, at, state, now, due } = file;
  const stage = stages[at];
  return (
    <li
      className="animate-rise border-t border-line max-md:first:border-t-0"
      style={{ animationDelay: `${Math.min(order, 14) * 30}ms` }}
    >
      <Link
        href={`/process-flows/files/${id}`}
        className={cx(
          row,
          "group relative grid gap-y-3.5 px-5 py-4 transition-colors hover:bg-hover focus-visible:-outline-offset-2 md:items-center md:py-0",
        )}
      >
        <span className="md:py-4">
          <b className="block text-[1.125rem] leading-tight font-[620] tabular-nums transition-colors group-hover:text-cyan">
            {id}
          </b>
          <span className="text-small text-dim">
            {buyer}, {po}
          </span>
        </span>

        <span aria-hidden className={cx(track, "self-stretch")}>
          {stages.map(({ name }, index) => (
            <span
              key={name}
              className={cx(
                "relative grid min-h-8 place-items-center",
                startsGroup(index) && "md:border-l md:border-line",
              )}
            >
              {/* the line through all stages, green up to where the file is */}
              {index > 0 && (
                <span
                  className={cx(
                    "absolute right-1/2 left-0 h-0.5",
                    index <= at ? "bg-ok" : "bg-line",
                  )}
                />
              )}
              {index < stages.length - 1 && (
                <span
                  className={cx(
                    "absolute right-0 left-1/2 h-0.5",
                    index < at ? "bg-ok" : "bg-line",
                  )}
                />
              )}
              <span className="relative">
                <FileNode state={nodeState(file, index)} />
              </span>
            </span>
          ))}
        </span>

        <span className="block pr-7 text-small leading-[1.35] md:py-4">
          <b className={cx("block text-body font-[620]", fileText[state])}>
            {stage?.name ?? fileWords[state]}
            {stage && <span className="sr-only">, {fileWords[state].toLowerCase()}</span>}
          </b>
          <span className="block text-soft">{now}</span>
          {due && <span className="block text-dim">Due {due.replace(/^T/, "t")}</span>}
        </span>
        <CaretRightIcon
          aria-hidden
          weight="bold"
          className="absolute top-5 right-4 size-4 text-dim transition-transform duration-200 group-hover:translate-x-0.5 md:top-1/2 md:-translate-y-1/2"
        />
      </Link>
    </li>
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
      className="min-h-10 rounded-full px-4 text-small text-soft inset-ring inset-ring-line transition-colors hover:text-bright hover:inset-ring-edge aria-pressed:bg-cyan aria-pressed:text-on-cyan aria-pressed:inset-ring-transparent"
    >
      <b className="font-[650] tabular-nums">{count}</b> {children}
    </button>
  );
}
