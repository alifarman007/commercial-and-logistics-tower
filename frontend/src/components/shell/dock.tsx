"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useLayoutEffect, useRef } from "react";
import { isOpen, navItemsFor } from "@/data/navigation";
import { cx } from "@/lib/cx";
import { useUser } from "./user";

/** Menu at the bottom of phones and tablets. On phones only the open page shows its name. */
export function Dock() {
  const pathname = usePathname();
  const navItems = navItemsFor(useUser().role);
  const nav = useRef<HTMLElement>(null);
  const marker = useRef<HTMLSpanElement>(null);

  // The tabs have different widths, so the marker is measured.
  useLayoutEffect(() => {
    const place = () => {
      const tab = nav.current?.querySelector<HTMLElement>("[aria-current]");
      if (!marker.current) return;
      marker.current.style.opacity = tab ? "1" : "0";
      if (!tab) return;
      marker.current.style.width = `${tab.offsetWidth}px`;
      marker.current.style.height = `${tab.offsetHeight}px`;
      marker.current.style.transform = `translate(${tab.offsetLeft}px, ${tab.offsetTop}px)`;
    };
    place();
    const observer = new ResizeObserver(place);
    if (nav.current) observer.observe(nav.current);
    return () => observer.disconnect();
  }, [pathname]);

  return (
    <nav
      ref={nav}
      aria-label="Main"
      className="on-nav fixed bottom-[max(0.75rem,env(safe-area-inset-bottom))] left-1/2 z-30 flex w-max max-w-[calc(100vw-1rem)] -translate-x-1/2 rounded-2xl bg-nav p-1.25 shadow-[0_20px_50px_-10px_var(--color-shade)] inset-ring inset-ring-rule sm:gap-0.5 desk:hidden"
    >
      <span
        ref={marker}
        aria-hidden
        className="absolute top-0 left-0 rounded-xl bg-plate transition-[transform,width] duration-400 ease-swiss"
      />
      {navItems.map(({ href, label, icon: Icon }) => {
        const open = isOpen(href, pathname);
        return (
          <Link
            key={href}
            href={href}
            aria-current={open ? "page" : undefined}
            className="relative z-1 flex h-12 min-w-10.5 items-center justify-center gap-1.75 rounded-xl px-2.5 text-sm whitespace-nowrap text-menu transition-colors aria-[current]:pr-3.25 aria-[current]:text-bright max-[359px]:min-w-8.5 max-[359px]:px-1.5 sm:h-13 sm:flex-col sm:gap-0.75 sm:px-3.25! sm:text-micro sm:leading-tight"
          >
            <Icon
              aria-hidden
              weight={open ? "fill" : "regular"}
              className={cx("size-5.5 shrink-0", open && "text-cyan")}
            />
            <span className={cx(!open && "sr-only sm:not-sr-only sm:whitespace-nowrap")}>
              {label}
            </span>
          </Link>
        );
      })}
    </nav>
  );
}
