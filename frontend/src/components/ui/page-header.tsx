import type { ReactNode } from "react";
import { PageTitle } from "./page-title";

export function PageHeader({ title, children }: { title: string; children: ReactNode }) {
  return (
    <header className="mb-8 flex flex-col gap-5.5 desk:mb-11">
      <PageTitle text={title} />
      <p className="max-w-[60ch] text-body text-pretty text-soft desk:text-lead">{children}</p>
    </header>
  );
}
