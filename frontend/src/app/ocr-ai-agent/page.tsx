import type { Metadata } from "next";
import { connection } from "next/server";
import { OcrWorkspace } from "@/features/ocr/ocr-workspace";

export const metadata: Metadata = { title: "OCR AI Agent" };

export default async function OcrPage() {
  await connection(); // the open document is in the address, so the page is made per request
  return <OcrWorkspace />;
}
