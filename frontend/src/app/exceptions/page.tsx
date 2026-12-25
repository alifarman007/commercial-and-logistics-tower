import type { Metadata } from "next";
import { SoonHeader } from "@/components/ui/soon-header";
import { ExceptionBelt } from "@/features/exceptions/exception-belt";

export const metadata: Metadata = { title: "Exceptions" };

export default function ExceptionsPage() {
  return (
    <div className="overflow-x-clip pt-7 pb-30 desk:pt-11 desk:pb-10">
      <div className="page-x">
        <SoonHeader page="Exceptions">
          When a bot cannot finish a job, the case will drop out of the line and wait here for you.
        </SoonHeader>
      </div>
      <div className="mt-10 desk:mt-14">
        <ExceptionBelt />
      </div>
    </div>
  );
}
