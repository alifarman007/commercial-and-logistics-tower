"use client";

import { CaretDownIcon, SignOutIcon } from "@phosphor-icons/react";
import { useState } from "react";
import type { Role } from "@/lib/access";
import { cx } from "@/lib/cx";
import { Popover } from "./popover";
import { ThemeSwitch } from "./theme-switch";
import { useUser } from "./user";
import { WorkforceControls } from "./workforce-controls";

const roleNames: Record<Role, string> = { admin: "Administrator", member: "Team member" };

const initialsOf = (name: string) =>
  name
    .split(/\s+/)
    .map((word) => word.charAt(0))
    .join("")
    .slice(0, 2)
    .toUpperCase();

/**
 * In the sidebar: a row with the name and role. In the bar of small screens: only the picture, and
 * the menu also holds Live monitoring and the theme, because there is no sidebar.
 */
export function ProfileMenu({ place }: { place: "sidebar" | "bar" }) {
  const { name, role } = useUser();
  const label = `${name}, ${roleNames[role]}`;

  if (place === "bar") {
    return (
      <Popover label={label} trigger={<Avatar className="size-9.5 text-micro" />}>
        {() => (
          <>
            <div className="flex items-center gap-3.25 px-3 pt-2.5 pb-3">
              <Avatar className="size-11.5 text-body" />
              <Name className="[&>b]:text-[1.0625rem] [&>small]:text-small" />
            </div>
            <WorkforceControls heading={false} className="border-t border-line pt-1" />
            <div className="flex items-center justify-between px-2.5 pt-3 pb-1.5">
              <span className="text-small font-[620]">Dark mode</span>
              <ThemeSwitch />
            </div>
            <Account className="border-t border-line pt-2" />
          </>
        )}
      </Popover>
    );
  }

  return (
    <Popover
      place="above"
      label={label}
      className="min-h-15 w-full gap-2 border-b border-rule py-2.25 pr-1.5 pl-1 text-left hover:bg-hover"
      trigger={
        <>
          <Avatar className="size-8 text-micro" />
          <Name className="min-w-0 flex-1" />
          <CaretDownIcon
            aria-hidden
            weight="bold"
            className="size-3.5 shrink-0 rotate-180 transition-transform duration-350 ease-swiss group-aria-expanded/pop:rotate-0"
          />
        </>
      }
    >
      {() => <Account />}
    </Popover>
  );
}

function Account({ className }: { className?: string }) {
  const { email } = useUser();
  const [leaving, setLeaving] = useState(false);
  const leave = async () => {
    setLeaving(true);
    const answer = await fetch("/api/session", { method: "DELETE" }).catch(() => null);
    if (answer?.ok)
      window.location.replace("/login"); // loads fresh, so nothing of this person stays
    else setLeaving(false);
  };

  return (
    <div className={className}>
      <p className="px-1.5 py-1 text-small break-words text-soft">{email}</p>
      <button
        type="button"
        onClick={leave}
        disabled={leaving}
        className="flex min-h-11 w-full items-center gap-2.5 rounded-md px-1.5 text-small font-[620] text-ink transition-colors duration-200 hover:bg-hover hover:text-bright"
      >
        <SignOutIcon aria-hidden className="size-5 shrink-0" />
        {leaving ? "Signing out…" : "Sign out"}
      </button>
    </div>
  );
}

function Name({ className }: { className?: string }) {
  const { name, role } = useUser();
  return (
    <span className={cx("whitespace-nowrap", className)}>
      <b className="block text-small leading-tight font-[620] text-ink">{name}</b>
      <small className="block text-micro leading-tight tracking-[-0.01em] text-dim">
        {roleNames[role]}
      </small>
    </span>
  );
}

function Avatar({ className }: { className?: string }) {
  const { name } = useUser();
  return (
    <span
      aria-hidden
      className={cx(
        "grid shrink-0 place-items-center rounded-full bg-tint font-mono leading-none font-semibold tracking-[0.02em] text-cyan inset-ring-[1.5px] inset-ring-tint-edge",
        className,
      )}
    >
      {initialsOf(name)}
    </span>
  );
}
