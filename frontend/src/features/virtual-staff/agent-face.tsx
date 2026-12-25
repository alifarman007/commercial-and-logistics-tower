import { useId, type ReactNode } from "react";
import type { AgentId } from "@/data/agents";
import { cx } from "@/lib/cx";

// Every agent has a face shaped like its job. Drawn on a grid of 120 x 124.

type Face = {
  /** Outline of the head. */
  body: string;
  /** Height of the dark visor. */
  visor: number;
  behind?: ReactNode;
  details?: ReactNode;
  /** Draw the details once more outside the outline, because they stick out. */
  detailsStickOut?: boolean;
};

const skin = "fill-(--face) transition-[fill] duration-300";
const wire = "fill-none stroke-(--face) transition-[stroke] duration-300";
const cut = "fill-panel opacity-24";

const seal = (() => {
  let path = "";
  for (let step = 0; step <= 96; step++) {
    const angle = (step / 96) * Math.PI * 2;
    const radius = 43 + 5 * Math.cos(angle * 12);
    const x = (60 + radius * Math.cos(angle)).toFixed(1);
    const y = (72 + radius * Math.sin(angle)).toFixed(1);
    path += `${step ? "L" : "M"}${x} ${y}`;
  }
  return `${path}Z`;
})();

const faces: Record<AgentId, Face> = {
  // a small planet with a ring: everything turns around it
  ctl00: {
    body: "M60 28a44 44 0 1 1 0 88 44 44 0 0 1 0-88Z",
    visor: 48,
    behind: (
      <>
        <path className={wire} d="M60 28V12" strokeWidth="5" />
        <circle className={skin} cx="60" cy="10" r="6" />
        <path
          className={wire}
          d="M0 74A60 17 0 0 1 120 74"
          strokeWidth="4.5"
          transform="rotate(-16 60 74)"
        />
      </>
    ),
    details: (
      <g transform="rotate(-16 60 74)" fill="none">
        <path d="M0 74A60 17 0 0 0 120 74" className="stroke-panel" strokeWidth="13" />
        <path className={wire} d="M0 74A60 17 0 0 0 120 74" strokeWidth="4.5" />
      </g>
    ),
    detailsStickOut: true,
  },
  // folder
  imp01: {
    body: "M14 36a4 4 0 0 1 4-4h28l9 11h47a4 4 0 0 1 4 4v63a4 4 0 0 1-4 4H18a4 4 0 0 1-4-4Z",
    visor: 62,
    details: <path className={cut} d="M14 47h92v5H14z" />,
  },
  // calendar
  imp02: {
    body: "M16 36a6 6 0 0 1 6-6h76a6 6 0 0 1 6 6v74a6 6 0 0 1-6 6H22a6 6 0 0 1-6-6Z",
    visor: 62,
    details: (
      <>
        <path className={cut} d="M16 36a6 6 0 0 1 6-6h76a6 6 0 0 1 6 6v12H16z" />
        <path className={wire} d="M38 20v18M82 20v18" strokeWidth="7" strokeLinecap="round" />
      </>
    ),
    detailsStickOut: true,
  },
  // bank
  imp03: {
    body: "M60 14 110 44v7H10v-7ZM20 56h80v44H20ZM10 104h100v12H10Z",
    visor: 62,
    details: <circle className={cut} cx="60" cy="36" r="6" />,
  },
  // document
  imp04: {
    body: "M26 16h46l24 24v72a4 4 0 0 1-4 4H26a4 4 0 0 1-4-4V20a4 4 0 0 1 4-4Z",
    visor: 56,
    details: <path className={cut} d="M72 16v20a4 4 0 0 0 4 4h20z" />,
  },
  // container on a hook
  imp05: {
    body: "M8 48h104v64H8Z",
    visor: 64,
    behind: (
      <path
        className={wire}
        d="M60 4v14M60 18 16 46M60 18l44 28"
        strokeWidth="4.5"
        strokeLinejoin="round"
      />
    ),
    details: (
      <path className={cut} d="M14 54h4v52h-4zM22 54h4v52h-4zM94 54h4v52h-4zM102 54h4v52h-4z" />
    ),
  },
  // shield
  imp06: {
    body: "M60 14 102 28v38c0 26-20 42-42 50C38 108 18 92 18 66V28Z",
    visor: 48,
    details: <path className={cut} d="M60 88h10l-10 16-10-16z" />,
  },
  // bill
  com07: {
    body: "M22 14h76v102l-9.5-8-9.5 8-9.5-8-9.5 8-9.5-8-9.5 8-9.5-8-9.5 8Z",
    visor: 52,
    details: <path className={cut} d="M34 24h30v5H34zM34 34h18v5H34zM74 24h12v15H74z" />,
  },
  // ship
  exp08: {
    body: "M34 34h52v28h26L98 114H22L8 62h26Z",
    visor: 64,
    behind: (
      <>
        <path className={skin} d="M66 12h14v20H66z" />
        <path className={wire} d="M46 34V16" strokeWidth="4.5" />
      </>
    ),
    details: <path className={cut} d="M66 16h14v5H66z" />,
  },
  // screen
  exp09: {
    body: "M10 34a6 6 0 0 1 6-6h88a6 6 0 0 1 6 6v68a6 6 0 0 1-6 6H16a6 6 0 0 1-6-6Z",
    visor: 58,
    behind: <path className={skin} d="M42 108h36l4 10H38z" />,
    details: (
      <>
        <path className={cut} d="M10 34a6 6 0 0 1 6-6h88a6 6 0 0 1 6 6v10H10z" />
        <circle cx="20" cy="36" r="2.6" className="fill-page" />
        <circle cx="29" cy="36" r="2.6" className="fill-page" />
      </>
    ),
  },
  // rubber stamp
  exp10: {
    body: "M60 8c10 0 16 7 16 15 0 9-7 12-7 23h27a6 6 0 0 1 6 6v46H18V52a6 6 0 0 1 6-6h27c0-11-7-14-7-23 0-8 6-15 16-15ZM12 103h96v13H12Z",
    visor: 58,
  },
  // spool of thread
  cus11: {
    body: "M18 22h84a4 4 0 0 1 4 4v10H14V26a4 4 0 0 1 4-4ZM24 40h72v62H24ZM14 106h92v10H14Z",
    visor: 58,
    behind: <path className={wire} d="M96 96c14 4 14 14 6 22" strokeWidth="3" />,
    details: (
      <path className={cut} d="M24 44h72v3H24zM24 50h72v3H24zM24 92h72v3H24zM24 98h72v3H24z" />
    ),
  },
  // seal
  cus12: { body: seal, visor: 58 },
  // padlock
  cus13: {
    body: "M20 50h80a6 6 0 0 1 6 6v54a6 6 0 0 1-6 6H20a6 6 0 0 1-6-6V56a6 6 0 0 1 6-6Z",
    visor: 62,
    behind: <path className={wire} d="M38 52V36a22 22 0 0 1 44 0v16" strokeWidth="10" />,
    details: <path className={cut} d="M57 98h6v11h-6z" />,
  },
};

/** The eyes move by --eye-x and --eye-y, which the page sets from the pointer. */
export function AgentFace({
  id,
  awake,
  blinkDelay = 0,
  className,
}: {
  id: AgentId;
  /** Bright instead of grey. */
  awake?: boolean;
  blinkDelay?: number;
  className?: string;
}) {
  const clip = useId();
  const { body, visor, behind, details, detailsStickOut } = faces[id];
  const eye = {
    className: "origin-center animate-blink fill-cyan [transform-box:fill-box]",
    style: { animationDelay: `-${blinkDelay}s` },
  };

  return (
    <svg
      viewBox="0 0 120 124"
      aria-hidden
      data-face
      className={cx(
        "block h-auto overflow-visible",
        awake ? "[--face:#ecf3f8]" : "[--face:#6f8aa0] group-hover:[--face:#a9c4d4]",
        className,
      )}
    >
      <clipPath id={clip}>
        <path d={body} />
      </clipPath>
      {behind}
      <path className={skin} d={body} />
      <g clipPath={`url(#${clip})`}>
        <rect x="66" width="60" height="124" className="fill-page opacity-16" />
        {details}
      </g>
      {detailsStickOut && details}
      <rect
        x="31"
        y={visor}
        width="58"
        height="28"
        rx={id === "ctl00" ? 14 : 9}
        className="fill-page"
      />
      <g className="[transform:translate(calc(var(--eye-x,0)*1px),calc(var(--eye-y,0)*1px))]">
        {id === "ctl00" ? (
          <rect x="42" y={visor + 11} width="36" height="7" rx="3.5" {...eye} />
        ) : (
          <>
            <circle cx="47" cy={visor + 14} r="6" {...eye} />
            <circle cx="73" cy={visor + 14} r="6" {...eye} />
          </>
        )}
      </g>
    </svg>
  );
}
