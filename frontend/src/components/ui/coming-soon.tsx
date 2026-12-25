import type { ReactNode } from "react";
import { cx } from "@/lib/cx";
import { Badge } from "./badge";
import { PageHeader } from "./page-header";

/** A page that is not built yet: what it is for, what will be on it, and a picture if there is one. */
export function ComingSoon({
  title,
  lead,
  meta,
  points,
  picture,
  children,
}: {
  title: string;
  lead: string;
  /** A small line above the list, for example the time. */
  meta?: ReactNode;
  points: { name: string; detail: string }[];
  picture?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="page-x pt-7 pb-30 desk:pt-9 desk:pb-12">
      <PageHeader title={title} badge={<Badge tone="accent">Coming soon</Badge>}>
        {lead}
      </PageHeader>
      <div
        className={cx(
          "grid overflow-hidden card",
          picture ? "md:grid-cols-[minmax(0,1fr)_minmax(0,1.35fr)]" : "max-w-180",
        )}
      >
        <div className="flex flex-col p-6 desk:p-9">
          {meta}
          <h2 className="mb-3 heading text-[1.125rem]">What will be here</h2>
          <ul>
            {points.map(({ name, detail }) => (
              <li key={name} className="border-t border-line py-3.5">
                <b className="block font-semibold">{name}</b>
                <span className="text-dim">{detail}</span>
              </li>
            ))}
          </ul>
          {children}
        </div>
        {picture && (
          <div className="grid place-items-center border-t border-line bg-nav md:border-t-0 md:border-l">
            {picture}
          </div>
        )}
      </div>
    </div>
  );
}
