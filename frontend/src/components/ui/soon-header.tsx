import type { ReactNode } from "react";
import { Eyebrow } from "./eyebrow";
import { PageTitle } from "./page-title";

/** Header of a page that is not built yet. The eyebrow says which page it is. */
export function SoonHeader({ page, children }: { page: string; children: ReactNode }) {
  return (
    <header className="flex flex-col gap-4.5">
      <Eyebrow>{page}</Eyebrow>
      <PageTitle text="Coming soon" size="soon" />
      <p className="max-w-[44ch] text-body text-pretty text-soft desk:text-lead">{children}</p>
    </header>
  );
}
