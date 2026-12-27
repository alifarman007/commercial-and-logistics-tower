"use client";

import { useEffect, useRef } from "react";
import { cx } from "@/lib/cx";
import { prefersCalm } from "@/lib/media";
import { setTheme, useTheme } from "@/lib/theme";
import type { Theme } from "@/lib/theme-key";
import { drawDots, morphDots } from "./theme-dots";

/**
 * Night on the left, day on the right. The key slides over while its dots fall apart and gather
 * again as the other picture. Colours and light are in globals.css, under "Theme switch".
 */
export function ThemeSwitch({ className }: { className?: string }) {
  const theme = useTheme();
  const canvas = useRef<HTMLCanvasElement>(null);
  const shown = useRef<Theme | null>(null);

  useEffect(() => {
    const picture = canvas.current;
    if (!picture) return;
    const before = shown.current;
    shown.current = theme;
    let stop = () => {};
    if (before && before !== theme && !prefersCalm()) stop = morphDots(picture, before, theme);

    // Draws the first picture, and again when the size changes, for example by zooming.
    let size = before ? picture.clientWidth : 0;
    const observer = new ResizeObserver(() => {
      if (!picture.clientWidth || picture.clientWidth === size) return;
      size = picture.clientWidth;
      stop();
      drawDots(picture, theme);
    });
    observer.observe(picture);
    if (before && (before === theme || prefersCalm())) drawDots(picture, theme);
    return () => {
      stop();
      observer.disconnect();
    };
  }, [theme]);

  const dark = theme === "dark";
  return (
    <button
      type="button"
      role="switch"
      aria-checked={dark}
      aria-label="Dark mode"
      title={dark ? "Change to light mode" : "Change to dark mode"}
      onClick={(event) => setTheme(dark ? "light" : "dark", event.currentTarget)}
      className={cx("theme-switch", className)}
    >
      <span aria-hidden className="theme-key">
        <canvas ref={canvas} className="size-full" />
      </span>
    </button>
  );
}
