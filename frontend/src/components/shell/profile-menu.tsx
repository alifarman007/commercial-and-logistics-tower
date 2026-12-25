"use client";

import { ChevronDown } from "lucide-react";
import { cx } from "@/lib/cx";
import { Clock } from "./clock";
import { Popover } from "./popover";
import { WorkforceControls } from "./workforce-controls";

// Sample person until sign-in is built.
const person = { name: "A. Rahman", role: "Commercial Duty Manager", initials: "AR" };

const note = "Sample profile. Sign-in is not built yet.";

/**
 * In the sidebar: a row with the name and role. In the bar of small screens: only the picture, and
 * the menu also holds the clock and Live monitoring, because there is no sidebar.
 */
export function ProfileMenu({ place }: { place: "sidebar" | "bar" }) {
  const label = `${person.name}, ${person.role}`;

  if (place === "bar") {
    return (
      <Popover label={label} trigger={<Avatar className="size-9.5 text-micro" />}>
        {() => (
          <>
            <div className="flex items-center gap-3.25 px-3 pt-2.5 pb-3">
              <Avatar className="size-11.5 text-body" />
              <Name className="[&>b]:text-[1.0625rem] [&>small]:text-small" />
            </div>
            <p className="px-3 pt-1 pb-3 text-small text-soft">{note}</p>
            <Clock className="border-t border-[#2b3f53] px-3 py-3" />
            <WorkforceControls
              heading={false}
              className="border-t border-[#2b3f53] pt-1 [&>button:last-child]:border-0"
            />
          </>
        )}
      </Popover>
    );
  }

  return (
    <Popover
      place="above"
      label={label}
      className="min-h-15 w-full gap-2 border-b border-rule py-2.25 pr-1.5 pl-1 text-left hover:bg-[#0c1826]"
      trigger={
        <>
          <Avatar className="size-8 text-micro" />
          <Name className="min-w-0 flex-1" />
          <ChevronDown
            aria-hidden
            strokeWidth={1.75}
            className="size-4 shrink-0 rotate-180 transition-transform duration-350 ease-swiss group-aria-expanded/pop:rotate-0"
          />
        </>
      }
    >
      {() => <p className="px-1.5 py-1 text-small text-soft">{note}</p>}
    </Popover>
  );
}

function Name({ className }: { className?: string }) {
  return (
    <span className={cx("whitespace-nowrap", className)}>
      <b className="block text-small leading-tight font-[620] text-[#d3dee8]">{person.name}</b>
      <small className="block text-micro leading-tight tracking-[-0.01em] text-dim">
        {person.role}
      </small>
    </span>
  );
}

function Avatar({ className }: { className?: string }) {
  return (
    <span
      aria-hidden
      className={cx(
        "grid shrink-0 place-items-center rounded-full bg-[#0a2c3c] font-mono leading-none font-semibold tracking-[0.02em] text-cyan inset-ring-[1.5px] inset-ring-[#1b627a]",
        className,
      )}
    >
      {person.initials}
    </span>
  );
}
