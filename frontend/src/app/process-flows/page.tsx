import type { Metadata } from "next";
import { PageHeader } from "@/components/ui/page-header";
import { bots } from "@/data/bots";
import { BotList } from "@/features/process-flows/bot-list";

export const metadata: Metadata = { title: "Process flows" };

export default function ProcessFlowsPage() {
  return (
    <div className="page-x pt-7 pb-30 desk:pt-9 desk:pb-14">
      <PageHeader title="Process flows">
        The {bots.length} RPA bots, step by step. Open a red step to see why it stopped and fix it.
      </PageHeader>
      <BotList />
      <p className="mt-5 text-small text-dim">
        These are sample runs. The real bots are not connected yet.
      </p>
    </div>
  );
}
