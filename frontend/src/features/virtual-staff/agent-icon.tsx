import {
  Archive,
  BadgeCheck,
  CalendarRange,
  Container,
  FileText,
  FolderOpen,
  Landmark,
  MonitorUp,
  Network,
  NotebookTabs,
  ReceiptText,
  ShieldCheck,
  Ship,
  Stamp,
  type LucideIcon,
} from "lucide-react";
import type { AgentId } from "@/data/agents";
import { cx } from "@/lib/cx";

const icons: Record<AgentId, LucideIcon> = {
  ctl00: Network,
  imp01: FolderOpen,
  imp02: CalendarRange,
  imp03: Landmark,
  imp04: FileText,
  imp05: Container,
  imp06: ShieldCheck,
  com07: ReceiptText,
  exp08: Ship,
  exp09: MonitorUp,
  exp10: Stamp,
  cus11: NotebookTabs,
  cus12: BadgeCheck,
  cus13: Archive,
};

/** An icon for the agent's kind of work. */
export function AgentIcon({
  id,
  active,
  className,
}: {
  id: AgentId;
  active?: boolean;
  className?: string;
}) {
  const Icon = icons[id];
  return (
    <span
      aria-hidden
      className={cx(
        "grid shrink-0 place-items-center rounded-sm border transition-colors duration-200",
        active ? "border-[#1b627a] bg-[#0a2c3c] text-cyan" : "border-line bg-raised text-soft",
        className,
      )}
    >
      <Icon className="size-1/2" strokeWidth={1.6} />
    </span>
  );
}
