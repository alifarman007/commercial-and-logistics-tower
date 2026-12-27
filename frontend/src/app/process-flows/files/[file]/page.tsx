import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { files } from "@/data/files";
import { FileDetail } from "@/features/process-flows/file-detail";

type Props = PageProps<"/process-flows/files/[file]">;

export const generateStaticParams = () => files.map(({ id }) => ({ file: id }));

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: `File ${(await params).file}` };
}

export default async function FilePage({ params }: Props) {
  const { file } = await params;
  if (!files.some(({ id }) => id === file)) notFound();
  return <FileDetail key={file} fileId={file} />;
}
