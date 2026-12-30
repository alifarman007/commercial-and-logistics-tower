"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { isOpen, navItemsFor } from "@/data/navigation";
import { cx } from "@/lib/cx";
import { Brand } from "./brand";
import { ProfileMenu } from "./profile-menu";
import { Separator } from "./separator";
import { ThemeSwitch } from "./theme-switch";
import { useUser } from "./user";
import { WorkforceControls } from "./workforce-controls";

/** Floating menu on the left, from 1040px wide. Smaller screens get the dock instead. */
export function Sidebar() {
  const pathname = usePathname();
  const navItems = navItemsFor(useUser().role);
  const open = navItems.findIndex((item) => isOpen(item.href, pathname));

  return (
    <header className="sticky top-0 z-20 hidden h-dvh p-3 pr-0 desk:block">
      <div className="on-nav flex h-full [scrollbar-width:none] flex-col overflow-y-auto rounded-2xl bg-nav px-4 pt-5 pb-4 shadow-[0_24px_60px_-24px_var(--color-shade)] inset-ring inset-ring-rule">
        <Brand className="mx-2 h-11" />
        <div className="mx-2 mt-5">
          <Separator />
        </div>

        <nav aria-label="Main" className="relative mt-6 flex shrink-0 flex-col gap-1">
          {open >= 0 && (
            // the plate behind the open page slides to the next one
            <span
              aria-hidden
              className="absolute inset-x-0 top-0 h-12.5 rounded-xl bg-plate transition-transform duration-400 ease-swiss"
              // one tab is 3.125rem high, plus the gap
              style={{ transform: `translateY(${open * 3.375}rem)` }}
            />
          )}
          {navItems.map(({ href, label, icon: Icon, badge }, index) => {
            const current = index === open;
            return (
              <Link
                key={href}
                href={href}
                aria-current={current ? "page" : undefined}
                className={cx(
                  "relative flex h-12.5 items-center gap-3.25 rounded-xl px-3.5 text-[0.96875rem] font-medium transition-colors duration-200 focus-visible:outline-offset-1",
                  current ? "text-bright" : "text-menu hover:bg-hover hover:text-bright",
                )}
              >
                <Icon
                  aria-hidden
                  weight={current ? "fill" : "regular"}
                  className={cx("size-5.5 shrink-0", current && "text-cyan")}
                />
                <span>{label}</span>
                {badge && (
                  <span className="ml-auto rounded-full border border-rule px-2 font-mono text-micro leading-[1.6] font-medium text-dim">
                    {badge}
                  </span>
                )}
              </Link>
            );
          })}
        </nav>

        <WorkforceControls className="mt-auto pt-3" />
        <ProfileMenu place="sidebar" />
        <div className="flex shrink-0 items-center justify-between gap-2 pt-4 pl-2">
          <p className="text-micro text-balance text-dim">Relentless pursuit of better</p>
          <ThemeSwitch />
        </div>
      </div>
    </header>
  );
}
