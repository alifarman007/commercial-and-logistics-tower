import type { TaskKind } from "@/data/tasks";
import { cx } from "@/lib/cx";

// The container stands for one task everywhere in the app.
const skins: Record<TaskKind, { fill: string; stroke: string; ribs: string; ribOpacity: number }> =
  {
    automated: { fill: "#23dafc", stroke: "none", ribs: "#050e19", ribOpacity: 0.32 },
    planned: { fill: "#cfe4ed", stroke: "none", ribs: "#050e19", ribOpacity: 0.32 },
    people: { fill: "#142a40", stroke: "#41607c", ribs: "#41607c", ribOpacity: 0.6 },
    ending: { fill: "#050e19", stroke: "#7e97ab", ribs: "none", ribOpacity: 0 },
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
        fill={skin.fill}
        stroke={skin.stroke}
        strokeWidth="1.8"
        strokeDasharray={kind === "ending" ? "5 4" : undefined}
      />
      {kind !== "ending" && (
        <path
          d={ribs.map((x) => `M${x} 5V23`).join("")}
          stroke={skin.ribs}
          strokeOpacity={skin.ribOpacity}
          strokeWidth="2"
        />
      )}
      <rect
        x="-3"
        y="-3"
        width="66"
        height="34"
        rx="5"
        fill="none"
        stroke="#fff"
        strokeWidth="3"
        className={cx(
          "transition-opacity duration-200",
          selected ? "opacity-100" : "opacity-0 group-hover/glyph:opacity-100",
        )}
      />
    </svg>
  );
}
