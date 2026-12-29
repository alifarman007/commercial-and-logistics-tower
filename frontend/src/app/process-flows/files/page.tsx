import type { Metadata } from "next";
import { PageHeader } from "@/components/ui/page-header";
import { stages } from "@/data/files";
import { FileList } from "@/features/process-flows/file-list";
import { ViewSwitch } from "@/features/process-flows/view-switch";

export const metadata: Metadata = { title: "Files" };

export default async function FilesPage({ searchParams }: PageProps<"/process-flows/files">) {
  // ?stage=5 shows one stage only, counted from 1
  const at = Number((await searchParams).stage) - 1;
  return (
    <div className="page-x pt-7 pb-30 desk:pt-11 desk:pb-18">
      <PageHeader title="Process flows">
        Every file on its way from the order to the archive. Red has stopped: open it to see what
        you have to do.
      </PageHeader>
      <ViewSwitch open="files" />
      <FileList stage={stages[at] ? at : null} />
      <p className="mt-5 text-small text-dim">
        These are sample files, to show how it will work. The numbers above the lines say how many
        files are in a stage.
      </p>
    </div>
  );
}
