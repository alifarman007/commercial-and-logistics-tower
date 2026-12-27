import Link from "next/link";
import type { Route } from "next";
import { bots } from "@/data/bots";
import { files } from "@/data/files";
import { cx } from "@/lib/cx";

const views: { id: "bots" | "files"; href: Route; name: string; count: number }[] = [
  { id: "bots", href: "/process-flows", name: "By bot", count: bots.length },
  { id: "files", href: "/process-flows/files", name: "By file", count: files.length },
];

/** The same work seen in two ways: what every bot does, or how far every file has come. */
export function ViewSwitch({ open }: { open: "bots" | "files" }) {
  return (
    <nav aria-label="View" className="mb-7 inline-flex rounded-lg bg-raised p-1">
      {views.map(({ id, href, name, count }) => (
        <Link
          key={id}
          href={href}
          scroll={false}
          aria-current={id === open ? "page" : undefined}
          className={cx(
            "flex h-10 items-center gap-2 rounded-md px-4.5 font-[620] transition-colors",
            id === open
              ? "bg-panel text-cyan shadow-[0_2px_8px_-3px_var(--color-shade)]"
              : "text-soft hover:text-bright",
          )}
        >
          {name}
          <span className="font-mono text-micro font-medium text-dim">{count}</span>
        </Link>
      ))}
    </nav>
  );
}
