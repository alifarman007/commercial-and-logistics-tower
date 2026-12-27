"use client";

import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { cx } from "@/lib/cx";

/** A button that opens a small panel. Closes on Escape, outside click and page change. */
export function Popover({
  label,
  trigger,
  className,
  place = "below",
  children,
}: {
  label: string;
  trigger: ReactNode;
  className?: string;
  /** `above` is for the foot of the sidebar: the panel is as wide as the button. */
  place?: "below" | "above";
  children: (close: () => void) => ReactNode;
}) {
  const id = useId();
  const pathname = usePathname();
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  // Remembering the page it was opened on closes it as soon as the page changes.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const open = openOn === pathname;
  const close = () => setOpenOn(null);

  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpenOn(null);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpenOn(null);
      button.current?.focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  return (
    <div ref={root} className={place === "above" ? "relative" : "sm:relative"}>
      <button
        ref={button}
        type="button"
        aria-label={label}
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpenOn(open ? null : pathname)}
        className={cx(
          "group/pop relative flex items-center text-soft transition duration-200 hover:text-bright aria-expanded:text-bright",
          place === "below" && "h-11 min-w-11 justify-center rounded-md",
          className,
        )}
      >
        {trigger}
      </button>
      <div
        id={id}
        hidden={!open}
        className={cx(
          "absolute z-10 rounded-xl bg-raised p-2.5 shadow-[0_30px_60px_-16px_var(--color-shade)] inset-ring inset-ring-line",
          place === "above"
            ? "inset-x-0 bottom-full mb-2 animate-rise"
            : "top-full right-3 mt-2 w-[calc(100vw-1.5rem)] animate-unfold sm:right-0 sm:w-85",
        )}
      >
        {open && children(close)}
      </div>
    </div>
  );
}
