import type { Metadata } from "next";
import { connection } from "next/server";
import { PageHeader } from "@/components/ui/page-header";
import { agents } from "@/data/agents";
import { StaffBoard } from "@/features/virtual-staff/staff-board";

export const metadata: Metadata = { title: "Virtual staff" };

export default async function VirtualStaffPage() {
  await connection(); // the chosen agent is in the address, so the page is made per request
  return (
    <div className="page-x pt-7 pb-30 desk:pt-9 desk:pb-14">
      <PageHeader title="Virtual staff">
        {agents.length} agents, each with one clear job. Choose one to see how it works and when it
        asks a person.
      </PageHeader>
      <StaffBoard />
    </div>
  );
}
