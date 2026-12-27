import Image from "next/image";
import Link from "next/link";
import logo from "../../../public/brand/epic-logo-light.png";
import { cx } from "@/lib/cx";

/** Epic Group logo, then C & L Tower, then the team in small. */
export function Brand({ className }: { className?: string }) {
  return (
    <Link
      href="/"
      data-brand // the intro flies to the parts in here
      className={cx("flex shrink-0 items-center gap-2.75 rounded-sm", className)}
    >
      <Image
        data-brand-part="logo"
        src={logo}
        alt="Epic Group"
        priority
        className="h-6.75 w-auto shrink-0"
      />
      <span data-brand-part="line" aria-hidden className="h-7.5 w-px shrink-0 bg-paper/20" />
      <span className="whitespace-nowrap">
        <b
          data-brand-part="name"
          className="block font-display text-[1.03125rem] leading-[1.2] font-[720] tracking-[-0.02em] [word-spacing:0.1em]"
        >
          C &amp; L Tower
        </b>
        <small className="block font-mono text-micro leading-[1.3] tracking-[-0.045em] text-dim transition-opacity duration-500">
          By Data &amp; AI Team
        </small>
      </span>
    </Link>
  );
}
