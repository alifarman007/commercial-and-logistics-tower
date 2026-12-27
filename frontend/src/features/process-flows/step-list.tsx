import { cx } from "@/lib/cx";
import { stepState, type Run } from "./engine";
import { stateText, stepWords } from "./labels";
import { StepDot } from "./step-dot";

/** Every step of a run by name, shown until one is chosen. */
export function StepList({ run, onSelect }: { run: Run; onSelect: (index: number) => void }) {
  const { bot } = run;
  return (
    <ol>
      {[...bot.steps, "Done"].map((step, index) => {
        const state = stepState(run, index);
        const last = index === bot.steps.length;
        return (
          <li key={index} className="animate-rise" style={{ animationDelay: `${index * 40}ms` }}>
            <button
              type="button"
              onClick={() => onSelect(index)}
              className="flex min-h-16.5 w-full items-center gap-4.5 border-b border-line text-left text-[1.125rem] transition-[color,padding] duration-300 ease-swiss hover:pl-2 hover:text-bright"
            >
              <StepDot
                state={state}
                label={last ? <Tick /> : index + 1}
                className="size-9 text-small"
              />
              <span>{step}</span>
              {!last && (
                <span
                  className={cx(
                    "ml-auto shrink-0 text-small",
                    state === "stopped" || state === "running" ? stateText[state] : "text-dim",
                  )}
                >
                  {stepWords[state]}
                </span>
              )}
            </button>
          </li>
        );
      })}
    </ol>
  );
}

function Tick() {
  return (
    <svg viewBox="0 0 18 18" aria-hidden className="size-4.5">
      <path
        d="M3.5 9.5l4 4 7-9"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
