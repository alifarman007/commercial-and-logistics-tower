/** Line under the logo. A small container travels along it and stops while monitoring is paused. */
export function Separator() {
  return (
    <div aria-hidden className="relative h-px shrink-0 bg-rule [clip-path:inset(-0.5rem_0)]">
      <span className="absolute -top-[0.21875rem] left-0 block h-2 w-full animate-ride paused:[animation-play-state:paused]">
        <span className="absolute top-[0.21875rem] -left-6.5 h-px w-17.5 bg-linear-to-r from-transparent via-cyan to-transparent" />
        <svg viewBox="0 0 18 8" className="absolute top-0 left-0 h-2 w-4.5 overflow-visible">
          {/* the outer frame has the sidebar colour, so the line stops just before the container */}
          <rect x="-3" y="-3" width="24" height="14" className="fill-nav" />
          <rect width="18" height="8" rx="1.2" className="fill-cyan" />
          <path
            d="M4.5 2v4M7.5 2v4M10.5 2v4M13.5 2v4"
            className="stroke-on-cyan opacity-45"
            strokeWidth="1.1"
          />
        </svg>
      </span>
    </div>
  );
}
