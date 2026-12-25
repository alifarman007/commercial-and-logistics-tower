import type { Metadata } from "next";
import { connection } from "next/server";
import { PageHeader } from "@/components/ui/page-header";
import { flowCount, tasks } from "@/data/tasks";
import { WorkItems } from "@/features/work-items/work-items";

export const metadata: Metadata = { title: "Work items" };

export default async function WorkItemsPage() {
  await connection(); // the chosen task is in the address, so the page is made per request
  return (
    <div className="page-x pt-7 pb-30 desk:pt-11 desk:pb-18">
      <PageHeader title="Work items">
        All {tasks.length} tasks, grouped into the {flowCount} flows they belong to. Each container
        is one task. Choose one to see what happens to it.
      </PageHeader>
      <WorkItems />
    </div>
  );
}
