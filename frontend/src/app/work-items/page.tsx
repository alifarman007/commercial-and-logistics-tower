import type { Metadata } from "next";
import { connection } from "next/server";
import { PageHeader } from "@/components/ui/page-header";
import { flowCount, tasks } from "@/data/tasks";
import { WorkItems } from "@/features/work-items/work-items";

export const metadata: Metadata = { title: "Work items" };

export default async function WorkItemsPage() {
  await connection(); // the chosen task is in the address, so the page is made per request
  return (
    <div className="page-x pt-7 pb-30 desk:pt-9 desk:pb-14">
      <PageHeader title="Work items">
        All {tasks.length} commercial and logistics tasks, in the {flowCount} flows they belong to.
        Open a row to see what changes.
      </PageHeader>
      <WorkItems />
    </div>
  );
}
