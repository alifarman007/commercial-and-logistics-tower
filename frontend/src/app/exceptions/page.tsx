import type { Metadata } from "next";
import Link from "next/link";
import { ComingSoon } from "@/components/ui/coming-soon";
import { ExceptionLine } from "@/features/exceptions/exception-line";

export const metadata: Metadata = { title: "Exceptions" };

export default function ExceptionsPage() {
  return (
    <ComingSoon
      title="Exceptions"
      lead="Cases that a bot could not finish and a person has to look at."
      points={[
        {
          name: "One list for all bots",
          detail: "Every stopped case in one place, the urgent ones first.",
        },
        { name: "The reason", detail: "What went wrong, in plain words, with the log." },
        {
          name: "The way to fix it",
          detail: "Correct the value, run it again, or mark it as done by hand.",
        },
      ]}
      picture={<ExceptionLine />}
    >
      <p className="border-t border-line pt-5 text-dim">
        Until then, stopped bots are shown in{" "}
        <Link href="/process-flows" className="text-cyan underline underline-offset-4">
          Process flows
        </Link>
        .
      </p>
    </ComingSoon>
  );
}
