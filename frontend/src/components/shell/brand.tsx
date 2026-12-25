import Image from "next/image";
import Link from "next/link";
import logo from "../../../public/brand/epic-logo-light.png";
import { cx } from "@/lib/cx";

/** Epic Group logo, then C & L Tower, then the team in small. */
export function Brand({ className }: { className?: string }) {
  return (
    <Link href="/" className={cx("flex shrink-0 items-center gap-2.75 rounded-sm", className)}>
      <Image src={logo} alt="Epic Group" priority className="h-6.75 w-auto shrink-0" />
      <span aria-hidden className="h-7.5 w-px shrink-0 bg-white/20" />
      <span className="whitespace-nowrap">
        <b className="block font-display text-[1rem] leading-[1.25] font-[650] tracking-[-0.015em] [word-spacing:0.08em]">
          C &amp; L Tower
        </b>
        <small className="block text-micro leading-[1.3] text-dim">By Data &amp; AI Team</small>
      </span>
    </Link>
  );
}
