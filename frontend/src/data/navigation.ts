import {
  FlowArrowIcon,
  ListChecksIcon,
  ScanIcon,
  SquaresFourIcon,
  UsersThreeIcon,
  WarningCircleIcon,
  type Icon,
} from "@phosphor-icons/react";
import type { Route } from "next";
import { isWithin, mayOpen, type Role } from "@/lib/access";
import { agents } from "./agents";
import { tasks } from "./tasks";

export type NavItem = { href: Route; label: string; icon: Icon; badge?: string };

const navItems: NavItem[] = [
  { href: "/", label: "Home", icon: SquaresFourIcon },
  { href: "/ocr-ai-agent", label: "OCR AI Agent", icon: ScanIcon },
  { href: "/work-items", label: "Work items", icon: ListChecksIcon, badge: String(tasks.length) },
  {
    href: "/virtual-staff",
    label: "Virtual staff",
    icon: UsersThreeIcon,
    badge: String(agents.length),
  },
  { href: "/exceptions", label: "Exceptions", icon: WarningCircleIcon, badge: "Soon" },
  { href: "/process-flows", label: "Process flows", icon: FlowArrowIcon },
];

/** The tabs this person may see. Who sees what is in lib/access.ts. */
export const navItemsFor = (role: Role) => navItems.filter(({ href }) => mayOpen(role, href));

export const isOpen = isWithin;
