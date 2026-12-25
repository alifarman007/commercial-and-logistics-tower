import type { TaskKind } from "@/data/tasks";
import { cx } from "@/lib/cx";

const skins: Record<TaskKind, string> = {
  automated: "fill-cyan stroke-cyan [--ribs:var(--color-on-cyan)]",
  planned: "fill-plate stroke-cyan [--ribs:var(--color-cyan)]",
  people: "fill-raised stroke-[#5b7892] [--ribs:#5b7892]",
  ending: "fill-none stroke-dim [stroke-dasharray:3_2.5] [--ribs:transparent]",
};

/** One task as a small container. Its look says what will happen to the task. */
export function ContainerGlyph({ kind, className }: { kind: TaskKind; className?: string }) {
  return (
    <svg
      viewBox="0 0 28 14"
      aria-hidden
      className={cx("h-3.5 w-7 shrink-0 stroke-[1.3]", skins[kind], className)}
    >
      <rect x="1" y="1" width="26" height="12" rx="1.5" />
      <path d="M6.5 4v6M10.25 4v6M14 4v6M17.75 4v6M21.5 4v6" stroke="var(--ribs)" opacity=".65" />
    </svg>
  );
}
