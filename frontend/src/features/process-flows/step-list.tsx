import { ChevronRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { stepState, type Run } from "./engine";
import { stateTones, stateWords } from "./labels";
import { StepDot } from "./step-dot";

/** Every step of a run by name, shown until one is chosen. */
export function StepList({ run, onSelect }: { run: Run; onSelect: (index: number) => void }) {
  const { bot } = run;
  return (
    <>
      <h2 className="mb-4 heading text-[1.25rem]">Steps</h2>
      <ol className="border-b border-line">
        {[...bot.steps, "Done"].map((step, index) => {
          const state = stepState(run, index);
          const last = index === bot.steps.length;
          return (
            <li key={index} className="border-t border-line">
              <button
                type="button"
                onClick={() => onSelect(index)}
                className="flex min-h-15 w-full items-center gap-4 py-2 text-left transition-colors hover:text-cyan"
              >
                <StepDot state={state} number={last ? undefined : index + 1} />
                <span className="flex-1 font-medium">{step}</span>
                {!last && <Badge tone={stateTones[state]}>{stateWords[state]}</Badge>}
                <ChevronRight aria-hidden className="size-4.5 text-dim" strokeWidth={1.75} />
              </button>
            </li>
          );
        })}
      </ol>
    </>
  );
}
