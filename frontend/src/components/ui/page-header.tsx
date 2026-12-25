import type { ReactNode } from "react";

/** Title of a page, one or two lines about it, and room for something on the right. */
export function PageHeader({
  title,
  badge,
  aside,
  children,
}: {
  title: string;
  badge?: ReactNode;
  aside?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="mb-7 flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
      <div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <h1 className="heading text-[1.625rem] desk:text-[2rem]">{title}</h1>
          {badge}
        </div>
        {children && <p className="mt-2 max-w-[72ch] text-body text-pretty text-dim">{children}</p>}
      </div>
      {aside}
    </header>
  );
}
