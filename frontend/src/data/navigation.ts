import {
  Box,
  GitBranch,
  LayoutDashboard,
  ScanText,
  TriangleAlert,
  UsersRound,
  type LucideIcon,
} from "lucide-react";
import type { Route } from "next";
import { agents } from "./agents";
import { tasks } from "./tasks";

export type NavItem = { href: Route; label: string; icon: LucideIcon; badge?: string };

export const navItems: NavItem[] = [
  { href: "/", label: "Home", icon: LayoutDashboard },
  { href: "/ocr-ai-agent", label: "OCR AI Agent", icon: ScanText, badge: "Soon" },
  { href: "/work-items", label: "Work items", icon: Box, badge: String(tasks.length) },
  {
    href: "/virtual-staff",
    label: "Virtual staff",
    icon: UsersRound,
    badge: String(agents.length),
  },
  { href: "/exceptions", label: "Exceptions", icon: TriangleAlert, badge: "Soon" },
  { href: "/process-flows", label: "Process flows", icon: GitBranch },
];

export const isOpen = (href: string, pathname: string) =>
  href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
