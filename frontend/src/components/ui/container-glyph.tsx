import type { TaskKind } from "@/data/tasks";
import { cx } from "@/lib/cx";

// The container stands for one task everywhere in the app.
const skins: Record<TaskKind, { box: string; ribs: string }> = {
  automated: { box: "fill-cyan", ribs: "stroke-on-cyan/35" },
  planned: { box: "fill-planned", ribs: "stroke-on-paper/35" },
  people: { box: "fill-people stroke-people-edge", ribs: "stroke-people-edge/60" },
  ending: { box: "fill-page stroke-dim", ribs: "" },
};

const ribs = [10, 16.5, 23, 29.5, 36, 42.5, 49];

export function ContainerGlyph({
  kind,
  selected,
  className,
}: {
  kind: TaskKind;
  selected?: boolean;
  className?: string;
}) {
  const skin = skins[kind];
  return (
    <svg
      viewBox="0 0 60 28"
      aria-hidden
      className={cx("block h-auto shrink-0 overflow-visible", className)}
    >
      <rect
        x="1"
        y="1"
        width="58"
        height="26"
        rx="2"
        className={skin.box}
        strokeWidth="1.8"
        strokeDasharray={kind === "ending" ? "5 4" : undefined}
      />
      {kind !== "ending" && (
        <path d={ribs.map((x) => `M${x} 5V23`).join("")} className={skin.ribs} strokeWidth="2" />
      )}
      <rect
        x="-3"
        y="-3"
        width="66"
        height="34"
        rx="5"
        fill="none"
        strokeWidth="3"
        className={cx(
          "stroke-bright transition-opacity duration-200",
          selected ? "opacity-100" : "opacity-0 group-hover/glyph:opacity-100",
        )}
      />
    </svg>
  );
}
