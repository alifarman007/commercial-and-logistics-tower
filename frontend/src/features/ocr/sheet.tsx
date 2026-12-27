import { useMemo, type MouseEvent, type ReactNode } from "react";
import { cx } from "@/lib/cx";
import ocr from "./ocr.module.css";
import { targetAt, type Target } from "./targets";
import type { Box } from "./types";

/**
 * One page at its real proportions. Whatever is under the pointer is marked, and a click copies it.
 * Text can still be selected with the mouse where `children` holds real text.
 */
export function Sheet({
  width,
  height,
  scale,
  targets,
  active,
  ticked,
  tip,
  marks,
  reading,
  onPoint,
  onCopy,
  children,
}: {
  width: number;
  height: number;
  /** Pixels of the screen for one unit of the page. */
  scale: number;
  targets: Target[];
  active: Target | null;
  /** The ids of the selected fields. */
  ticked: ReadonlySet<string>;
  /** The pointer is on this side, so this side explains what a click does. */
  tip: boolean;
  /** Shows where all fields are, and what the AI was not sure about. */
  marks: boolean;
  reading?: boolean;
  onPoint: (target: Target | null) => void;
  onCopy: (target: Target) => void;
  children: ReactNode;
}) {
  const marked = useMemo(() => targets.filter((target) => target.marked), [targets]);
  const under = (event: MouseEvent<HTMLElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    return targetAt(targets, (event.clientX - box.left) / scale, (event.clientY - box.top) / scale);
  };
  const at = ({ x, y, width: w, height: h }: Box) => ({
    left: x * scale - 3,
    top: y * scale - 2,
    width: w * scale + 6,
    height: h * scale + 4,
  });

  return (
    <div
      className="relative mx-auto shrink-0 rounded-[2px] bg-white shadow-[0_24px_60px_-24px_var(--color-shade),0_0_0_1px_var(--color-line)]"
      style={{ width: width * scale, height: height * scale }}
      onPointerMove={(event) => {
        if (!event.buttons) onPoint(under(event)); // not while text is being selected
      }}
      onPointerLeave={() => onPoint(null)}
      onClick={(event) => {
        const target = under(event);
        if (target && window.getSelection()?.isCollapsed !== false) onCopy(target);
      }}
    >
      {children}
      {marks &&
        marked.map((target) => (
          <span
            key={target.kind + target.id}
            aria-hidden
            className={cx(
              "pointer-events-none absolute rounded-[3px]",
              target.doubtful
                ? "bg-[#ff6f61]/15 outline-[1.5px] outline-[#e8503a] outline-dashed"
                : "bg-[#23dafc]/12 outline-1 outline-[#14b8d8]/65",
            )}
            style={at(target.box)}
          />
        ))}
      {marked.map(
        ({ kind, id, box, doubtful }) =>
          kind === "field" &&
          ticked.has(id) && (
            <span
              key={id}
              aria-hidden
              className={cx(
                "pointer-events-none absolute rounded-[3px] bg-[#23dafc]/35 outline-[1.5px]",
                doubtful ? "outline-[#e8503a] outline-dashed" : "outline-[#0b7f97]",
              )}
              style={at(box)}
            />
          ),
      )}
      {active && (
        <span
          aria-hidden
          className="pointer-events-none absolute rounded-[3px] bg-[#23dafc]/25 outline-2 outline-[#0fb3d3]"
          style={at(active.box)}
        />
      )}
      {active && tip && <Tip target={active} scale={scale} pageWidth={width * scale} />}
      {reading && (
        <span aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
          <span
            className={cx(
              ocr.beam,
              "absolute inset-x-0 h-0.75 bg-cyan shadow-[0_0_34px_8px_#23dafc66]",
              "before:absolute before:inset-x-0 before:bottom-full before:h-22 before:bg-linear-to-b before:from-transparent before:to-cyan/20",
            )}
          />
        </span>
      )}
    </div>
  );
}

function Tip({ target, scale, pageWidth }: { target: Target; scale: number; pageWidth: number }) {
  const { box, label, doubtful } = target;
  const below = box.y * scale < 36;
  const right = box.x * scale > pageWidth * 0.6;
  return (
    <span
      aria-hidden
      className="pointer-events-none absolute z-2 flex max-w-72 items-center gap-2 rounded-sm bg-on-paper px-2.5 py-1.25 text-micro font-medium whitespace-nowrap text-white shadow-[0_8px_24px_-6px_var(--color-shade)]"
      style={{
        top: below ? (box.y + box.height) * scale + 8 : box.y * scale - 8,
        transform: below ? undefined : "translateY(-100%)",
        ...(right
          ? { right: Math.max(0, pageWidth - (box.x + box.width) * scale) }
          : { left: Math.max(0, box.x * scale) }),
      }}
    >
      {label && <b className="truncate font-[650] text-cyan-light">{label}</b>}
      <span>{doubtful ? "Not sure, please compare" : "Click to copy"}</span>
    </span>
  );
}

/** Grey lines that stand for a page whose content is not known yet. */
export function BlankSheet({
  width,
  height,
  scale,
  children,
}: {
  width: number;
  height: number;
  scale: number;
  children?: ReactNode;
}) {
  const rows = [38, 62, 0, 84, 78, 90, 46, 0, 88, 82, 91, 74, 86, 0, 58, 40];
  return (
    <div
      className={cx(
        "relative mx-auto flex shrink-0 flex-col overflow-hidden rounded-[2px] bg-hover inset-ring inset-ring-line",
        children != null && "min-h-fit min-w-[min(20rem,100%)]", // a page can be lower than the message
      )}
      style={{ width: width * scale, height: height * scale }}
    >
      <div aria-hidden className="absolute inset-0 flex animate-pulse flex-col gap-[2.6%] p-[8%]">
        {rows.map((share, index) => (
          <span
            key={index}
            className="h-[1.5%] shrink-0 rounded-full bg-line"
            style={{ width: `${share}%` }}
          />
        ))}
      </div>
      {children && (
        <div className="relative m-auto flex rounded-xl bg-panel/95 shadow-[0_30px_60px_-16px_var(--color-shade)] inset-ring inset-ring-line">
          {children}
        </div>
      )}
    </div>
  );
}
