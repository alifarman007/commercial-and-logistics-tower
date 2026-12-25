"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { isOpen, navItems } from "@/data/navigation";
import { cx } from "@/lib/cx";
import { Brand } from "./brand";
import { Clock } from "./clock";
import { ProfileMenu } from "./profile-menu";
import { WorkforceControls } from "./workforce-controls";

/** Left menu, from 1040px wide. Smaller screens get the dock instead. */
export function Sidebar() {
  const pathname = usePathname();
  const open = navItems.findIndex((item) => isOpen(item.href, pathname));

  return (
    <header className="sticky top-0 z-20 hidden h-dvh [scrollbar-width:none] flex-col overflow-y-auto border-r border-rule bg-nav px-4 pt-5 pb-5 desk:flex">
      <Brand className="mx-2 h-11" />
      <div aria-hidden className="mx-2 mt-5 h-px shrink-0 bg-rule" />

      <nav aria-label="Main" className="relative -mx-1 mt-6 flex shrink-0 flex-col gap-px">
        {open >= 0 && <OpenTab index={open} />}
        {navItems.map(({ href, label, icon: Icon, badge }, index) => (
          <Link
            key={href}
            href={href}
            aria-current={index === open ? "page" : undefined}
            className={cx(
              "group relative z-1 flex h-13 items-center gap-3 rounded-md border-2 border-transparent pr-3.5 pl-4 text-body text-menu transition-colors",
              "hover:text-white focus-visible:outline-offset-1 focus-visible:outline-ink aria-[current]:text-cyan",
              // on hover, a quieter version of the open tab
              "before:absolute before:inset-0.5 before:-z-1 before:rounded-sm before:transition-colors",
              "not-aria-[current]:hover:border-cyan/35 not-aria-[current]:hover:before:bg-hover",
            )}
          >
            <Icon aria-hidden className="size-5 shrink-0" strokeWidth={1.75} />
            <span>{label}</span>
            {badge && (
              <span className="ml-auto rounded-full border border-rule px-2 text-micro leading-[1.6] text-dim tabular-nums">
                {badge}
              </span>
            )}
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

/** The open page: cyan ring, a small gap, a tinted plate and a bar. */
function OpenTab({ index }: { index: number }) {
  return (
    <span
      aria-hidden
      className={cx(
        "absolute inset-x-0 top-0 h-13 rounded-md border-2 border-cyan transition-transform duration-200 ease-out",
        "before:absolute before:inset-0.5 before:rounded-xs before:bg-plate",
        "after:absolute after:top-1/2 after:left-0.5 after:h-5 after:w-0.75 after:-translate-y-1/2 after:rounded-r-xs after:bg-cyan",
      )}
      // one tab is 3.25rem high, plus the 1px gap
      style={{ transform: `translateY(calc(${index} * (3.25rem + 1px)))` }}
    />
  );
}
