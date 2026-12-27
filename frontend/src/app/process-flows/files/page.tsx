import type { Metadata } from "next";
import { PageHeader } from "@/components/ui/page-header";
import { FileList } from "@/features/process-flows/file-list";
import { ViewSwitch } from "@/features/process-flows/view-switch";

export const metadata: Metadata = { title: "Files" };

export default function FilesPage() {
  return (
    <div className="page-x pt-7 pb-30 desk:pt-11 desk:pb-18">
      <PageHeader title="Process flows">
        Every file on its way from the order to the archive. Red has stopped: open it to see what
        you have to do.
      </PageHeader>
      <ViewSwitch open="files" />
      <FileList />
      <p className="mt-5 text-small text-dim">
        These are sample files, to show how it will work. The numbers above the lines say how many
        files are in a stage.
      </p>
    </div>
  );
}
