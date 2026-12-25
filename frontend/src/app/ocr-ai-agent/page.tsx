import type { Metadata } from "next";
import { ComingSoon } from "@/components/ui/coming-soon";
import { sampleDocuments } from "@/data/documents";
import { DocumentScan } from "@/features/ocr/document-scan";

export const metadata: Metadata = { title: "OCR AI Agent" };

export default function OcrPage() {
  return (
    <ComingSoon
      title="OCR AI Agent"
      lead="Upload a shipping document and get its details as data."
      points={[
        {
          name: "Choose the document type",
          detail: sampleDocuments.map(({ name }) => name).join(", "),
        },
        { name: "Upload the file", detail: "A scan, a photo or a PDF." },
        {
          name: "Check the details",
          detail: "The agent fills in the fields, and you confirm them.",
        },
      ]}
      picture={
        <div className="w-full max-w-88 px-6 py-7">
          <DocumentScan />
        </div>
      }
    />
  );
}
