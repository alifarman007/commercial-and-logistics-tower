"use client";

import { useEffect, useRef, useState } from "react";
import { Eyebrow } from "@/components/ui/eyebrow";
import { PageTitle } from "@/components/ui/page-title";
import { useDhakaTime } from "@/lib/clock";
import { useLive } from "@/lib/live";
import { useTheme } from "@/lib/theme";
import type { Theme } from "@/lib/theme-key";
import type { CranePalette } from "./crane-scene";

const palettes: Record<Theme, Omit<CranePalette, "page" | "accent">> = {
  dark: {
    box: "#23dafc",
    steel: 0x4f6c86,
    wire: 0x8fa2b3,
    ground: 0x14405a,
    casting: 0x0b5f73,
    shade: 0x14283c,
    name: "rgba(3,32,41,.88)",
  },
  light: {
    box: "#2f6bff",
    steel: 0x7d93c4,
    wire: 0x59647f,
    ground: 0x8ea6da,
    casting: 0x0b1a4a,
    shade: 0x9fb0d8,
    name: "#ffffff",
  },
};

/** Home for now: "Coming soon", one line, and a crane setting down one container. */
export function HomeStage() {
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const title = useRef<HTMLDivElement>(null);
  const text = useRef<HTMLParagraphElement>(null);
  const [flat, setFlat] = useState(false);
  const theme = useTheme();

  useEffect(() => {
    let dispose: (() => void) | undefined;
    let left = false;
    // three.js is big, so it loads after the page and only here
    import("./crane-scene")
      .then(({ startCraneScene }) => {
        if (left || !stage.current || !canvas.current || !title.current || !text.current) return;
        const colours = getComputedStyle(stage.current);
        dispose = startCraneScene(
          canvas.current,
          stage.current,
          { title: title.current, text: text.current },
          {
            ...palettes[theme],
            page: colours.getPropertyValue("--color-page").trim(),
            accent: colours.getPropertyValue("--color-cyan").trim(),
          },
        ).dispose;
      })
      .catch(() => {
        if (!left) setFlat(true); // no WebGL
      });
    return () => {
      left = true;
      dispose?.();
    };
  }, [theme]);

  return (
    <div
      ref={stage}
      className="relative h-[calc(100dvh-3.75rem)] min-h-130 overflow-hidden desk:h-dvh"
    >
      {flat ? (
        <FlatCrane />
      ) : (
        <canvas
          key={theme} // a new theme starts with a fresh canvas
          ref={canvas}
          role="img"
          aria-label="A gantry crane lowers one cyan container onto its marked place, then lifts it again."
          className="absolute inset-0 size-full"
        />
      )}
      <header className="pointer-events-none relative flex flex-col gap-4.5 page-x pt-7 desk:pt-11">
        <LiveStamp />
        <div ref={title}>
          <PageTitle text="Coming soon" size="soon" />
        </div>
        <p ref={text} className="max-w-[34ch] text-body text-pretty text-soft desk:text-lead">
          Home will show every bot at a glance, with smart search on top.
        </p>
      </header>
    </div>
  );
}

function LiveStamp() {
  const now = useDhakaTime();
  const { live, pausedAt } = useLive();
  const time = live ? now : pausedAt;
  return (
    <Eyebrow className="transition-colors duration-300 paused:text-dim">
      {live ? "Live operations" : "Paused"}
      {time && ` · ${time.day} ${time.year} · ${time.minute} UTC+6`}
    </Eyebrow>
  );
}

function FlatCrane() {
  return (
    <svg
      viewBox="0 0 1200 640"
      preserveAspectRatio="xMaxYMax meet"
      aria-hidden
      className="absolute inset-0 size-full"
    >
      <path
        d="M600 560H1160M660 560V190M1100 560V190M620 190H1140"
        className="stroke-steel"
        strokeWidth="8"
        fill="none"
      />
      <path d="M830 190V372M930 190V372" className="stroke-dim" strokeWidth="2" />
      <rect x="790" y="372" width="180" height="78" rx="3" className="fill-cyan" />
      <path
        d={Array.from({ length: 10 }, (_, index) => `M${808 + index * 16} 382v58`).join("")}
        className="stroke-on-cyan opacity-30"
        strokeWidth="4"
      />
      <path d="M770 560h220" className="stroke-cyan" strokeWidth="3" />
    </svg>
  );
}
