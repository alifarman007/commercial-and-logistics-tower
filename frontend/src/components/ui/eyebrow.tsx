import { cx } from "@/lib/cx";

/** Small line above a title. */
export function Eyebrow({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <p
      className={cx(
        "-mb-1.5 min-h-[1.5em] font-mono text-micro leading-normal font-medium text-cyan uppercase sm:tracking-[0.12em]",
        className,
      )}
    >
      {children}
    </p>
  );
}
