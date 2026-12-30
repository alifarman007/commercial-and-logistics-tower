import type { ComponentProps } from "react";
import { cx } from "@/lib/cx";

const looks = {
  accent: "bg-cyan text-on-cyan hover:bg-cyan-light",
  outline: "text-ink inset-ring-[1.5px] inset-ring-edge hover:text-cyan hover:inset-ring-cyan",
  // The next two sit on the cyan "Fix it" card.
  dark: "bg-on-cyan text-cyan hover:opacity-90 focus-visible:outline-on-cyan",
  "dark-outline":
    "text-on-cyan inset-ring-[1.5px] inset-ring-on-cyan hover:bg-cyan-light focus-visible:outline-on-cyan",
};

export function Button({
  look,
  className,
  ...props
}: ComponentProps<"button"> & { look: keyof typeof looks }) {
  return (
    <button
      type="button"
      {...props}
      className={cx(
        "inline-flex min-h-12 items-center justify-center gap-2.5 rounded-md px-4 text-body font-[650]",
        "transition duration-200 ease-swiss active:scale-[0.98]",
        looks[look],
        className,
      )}
    />
  );
}
