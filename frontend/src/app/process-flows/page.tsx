import type { Metadata } from "next";
import { PageHeader } from "@/components/ui/page-header";
import { bots } from "@/data/bots";
import { BotList } from "@/features/process-flows/bot-list";
import { ViewSwitch } from "@/features/process-flows/view-switch";

export const metadata: Metadata = { title: "Process flows" };

export default function ProcessFlowsPage() {
  return (
    <div className="page-x pt-7 pb-30 desk:pt-11 desk:pb-18">
      <PageHeader title="Process flows">
        The {bots.length} bots, step by step. Green is done. Red has stopped: open the red circle to
        see why and fix it.
      </PageHeader>
      <ViewSwitch open="bots" />
      <BotList />
      <p className="mt-5 text-small text-dim">
        These are sample runs, to show how it will work. Live bots are coming soon.
      </p>
    </div>
  );
}
