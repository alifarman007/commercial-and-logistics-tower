import type { ComponentProps } from "react";
import { cx } from "@/lib/cx";

const looks = {
  primary: "bg-cyan text-on-cyan hover:bg-cyan-light",
  outline: "border border-edge text-ink hover:border-cyan hover:text-cyan",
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
        "inline-flex min-h-11 items-center justify-center gap-2 rounded-sm px-4 text-body font-semibold transition-colors",
        looks[look],
        className,
      )}
    />
  );
}
