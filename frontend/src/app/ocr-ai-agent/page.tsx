import type { Metadata } from "next";
import { ComingSoon } from "@/components/ui/coming-soon";
import { sampleDocuments } from "@/data/documents";
import { SampleSheet } from "@/features/ocr/sample-sheet";

export const metadata: Metadata = { title: "OCR AI Agent" };

export default function OcrPage() {
  const [example] = sampleDocuments;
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
        example && (
          <div className="w-full max-w-92 px-6 py-8">
            <SampleSheet document={example} />
          </div>
        )
      }
    />
  );
}
