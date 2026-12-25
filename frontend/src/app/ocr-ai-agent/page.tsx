import type { Metadata } from "next";
import { SoonHeader } from "@/components/ui/soon-header";
import { DocumentScan } from "@/features/ocr/document-scan";

export const metadata: Metadata = { title: "OCR AI Agent" };

export default function OcrPage() {
  return (
    <div className="flex flex-col gap-10 overflow-x-clip page-x pt-7 pb-30 min-[700px]:flex-row min-[700px]:justify-between desk:pt-11 desk:pb-10">
      <SoonHeader page="OCR AI Agent">
        Upload a GSP, SAFTA or FOC document here, and the agent will read the details for you.
      </SoonHeader>
      <div className="mx-auto w-[min(18.75rem,62vw,43dvh)] shrink-0 min-[700px]:mx-[clamp(0rem,4vw,4.375rem)] min-[700px]:mt-7 min-[700px]:w-[min(20rem,41dvh,34vw)] desk:w-[min(25rem,47dvh)]">
        <DocumentScan />
      </div>
    </div>
  );
}
