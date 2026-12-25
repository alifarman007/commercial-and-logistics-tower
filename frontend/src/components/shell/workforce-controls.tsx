"use client";

import { BookOpen, Pause, Play } from "lucide-react";
import { LiveDot } from "@/components/ui/live-dot";
import { cx } from "@/lib/cx";
import { toggleLive, useLive } from "@/lib/live";
import { useBlueprint } from "./blueprint-panel";

const row =
  "group/row flex min-h-15 w-full items-center gap-2.5 border-b border-rule py-2.25 pr-1.5 pl-2.25 text-left transition-colors duration-250 hover:bg-[#0c1826]";
const icon = "size-4.5 text-soft transition duration-300 group-hover/row:text-cyan";

/** Live monitoring and the blueprint. In the sidebar, and in the profile menu on small screens. */
export function WorkforceControls({
  className,
  heading = true,
}: {
  className?: string;
  heading?: boolean;
}) {
  const { live } = useLive();
  const openBlueprint = useBlueprint();

  return (
    <section aria-label="Workforce controls" className={cx("shrink-0", className)}>
      {heading && (
        <h2 className="px-2.5 pb-2 font-mono text-micro font-medium tracking-[0.1em] text-dim">
          Workforce controls
        </h2>
      )}

      <button type="button" aria-pressed={live} onClick={toggleLive} className={row}>
        <span className="grid size-4.5 shrink-0 place-items-center">
          <LiveDot />
        </span>
        <Label
          name="Live monitoring"
          note={live ? "Events streaming normally" : "Paused, press to go live"}
        />
        <span aria-hidden className="relative size-4.5 shrink-0">
          <Pause
            strokeWidth={1.75}
            className={cx(icon, "absolute inset-0", !live && "scale-50 rotate-60 opacity-0")}
          />
          <Play
            strokeWidth={1.75}
            className={cx(
              icon,
              "absolute inset-0 text-cyan",
              live && "scale-50 -rotate-60 opacity-0",
            )}
          />
        </span>
      </button>

      <button type="button" aria-haspopup="dialog" onClick={openBlueprint} className={row}>
        <BookOpen aria-hidden strokeWidth={1.75} className={cx(icon, "shrink-0")} />
        <Label name="Workforce blueprint" note="Processes · controls · rollout" />
      </button>
    </section>
  );
}

function Label({ name, note }: { name: string; note: string }) {
  return (
    <span className="min-w-0 flex-1">
      <b className="block text-small font-[620] text-[#d3dee8]">{name}</b>
      <small className="block text-micro tracking-[-0.01em] whitespace-nowrap text-dim">
        {note}
      </small>
    </span>
  );
}
