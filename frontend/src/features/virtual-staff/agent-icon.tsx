import {
  ArchiveIcon,
  BankIcon,
  BoatIcon,
  CalendarCheckIcon,
  FilesIcon,
  FileTextIcon,
  FolderOpenIcon,
  GraphIcon,
  ReceiptIcon,
  ScrollIcon,
  SealCheckIcon,
  ShieldCheckIcon,
  StampIcon,
  TruckIcon,
  type Icon,
} from "@phosphor-icons/react";
import type { AgentId } from "@/data/agents";
import { cx } from "@/lib/cx";

const icons: Record<AgentId, Icon> = {
  ctl00: GraphIcon,
  imp01: FolderOpenIcon,
  imp02: CalendarCheckIcon,
  imp03: BankIcon,
  imp04: FileTextIcon,
  imp05: TruckIcon,
  imp06: ShieldCheckIcon,
  com07: ReceiptIcon,
  exp08: BoatIcon,
  exp09: FilesIcon,
  exp10: StampIcon,
  cus11: ScrollIcon,
  cus12: SealCheckIcon,
  cus13: ArchiveIcon,
};

/** An icon for the agent's kind of work, on a tile. */
export function AgentIcon({
  id,
  active,
  className,
}: {
  id: AgentId;
  active?: boolean;
  className?: string;
}) {
  const Picture = icons[id];
  return (
    <span
      aria-hidden
      className={cx(
        "grid shrink-0 place-items-center rounded-xl inset-ring transition-colors duration-250",
        active
          ? "bg-cyan text-on-cyan inset-ring-transparent"
          : "bg-panel text-soft inset-ring-line group-hover:text-cyan group-hover:inset-ring-tint-edge",
        className,
      )}
    >
      <Picture weight="duotone" className="size-[54%]" />
    </span>
  );
}
