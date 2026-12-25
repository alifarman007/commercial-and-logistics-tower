"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { isOpen, navItems } from "@/data/navigation";
import { cx } from "@/lib/cx";
import { Brand } from "./brand";
import { Clock } from "./clock";
import { ProfileMenu } from "./profile-menu";
import { Separator } from "./separator";
import { WorkforceControls } from "./workforce-controls";

/** Left menu, from 1040px wide. Smaller screens get the dock instead. */
export function Sidebar() {
  const pathname = usePathname();
  const open = navItems.findIndex((item) => isOpen(item.href, pathname));

  return (
    <header className="sticky top-0 z-20 hidden h-dvh [scrollbar-width:none] flex-col overflow-y-auto border-r border-rule bg-nav px-4 pt-5 pb-5 desk:flex">
      <Brand className="mx-2 h-11" />
      <div className="mx-2 mt-5">
        <Separator />
      </div>

      <nav aria-label="Main" className="relative -mx-1 mt-6 flex shrink-0 flex-col gap-px">
        {open >= 0 && <OpenTab index={open} />}
        {navItems.map(({ href, label, icon: Icon, badge }, index) => (
          <Link
            key={href}
            href={href}
            aria-current={index === open ? "page" : undefined}
            className={cx(
              "nav-link relative z-1 flex h-13.5 items-center gap-3.25 rounded-lg pr-3.5 pl-4.5 text-[0.96875rem] text-menu transition-colors duration-250",
              "hover:text-white focus-visible:outline-offset-1 focus-visible:outline-ink aria-[current]:text-cyan",
              // the plate behind the text on hover
              "before:absolute before:inset-1 before:-z-1 before:rounded-sm before:bg-hover before:opacity-0 before:transition-opacity before:duration-250",
              "not-aria-[current]:hover:before:opacity-100",
            )}
          >
            <Icon aria-hidden className="size-5 shrink-0" strokeWidth={1.75} />
            <span>{label}</span>
            {badge && (
              <span className="ml-auto rounded-full border border-rule px-2 font-mono text-micro leading-[1.6] font-medium text-dim">
                {badge}
              </span>
            )}
            <svg
              aria-hidden
              className="nav-ring pointer-events-none absolute inset-0 -z-1 size-full overflow-visible"
            >
              <rect pathLength="1" />
            </svg>
          </Link>
        ))}
      </nav>

      <WorkforceControls className="mt-auto pt-3" />
      <ProfileMenu place="sidebar" />
      <Clock className="px-2 pt-3.5" />
      <p className="shrink-0 px-2 pt-1.5 text-micro text-dim">Relentless pursuit of better</p>
    </header>
  );
}

/** The open page: cyan ring, a small gap, a tinted plate and a bar. It slides to the next tab. */
function OpenTab({ index }: { index: number }) {
  return (
    <span
      aria-hidden
      className={cx(
        "absolute inset-x-0 top-0 h-13.5 rounded-lg border-2 border-cyan transition-transform duration-550 ease-swiss",
        "before:absolute before:inset-0.5 before:rounded-sm before:bg-plate",
        "after:absolute after:top-1/2 after:left-0.5 after:h-5 after:w-0.75 after:-translate-y-1/2 after:rounded-r-xs after:bg-cyan",
      )}
      // one tab is 3.375rem high, plus the 1px gap
      style={{ transform: `translateY(calc(${index} * (3.375rem + 1px)))` }}
    />
  );
}
