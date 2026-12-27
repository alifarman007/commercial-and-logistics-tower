import {
  CircleNotchIcon as LoaderCircle,
  FileImageIcon as FileImage,
  FileTextIcon as FileText,
  FileXlsIcon as FileSpreadsheet,
  PresentationChartIcon as Presentation,
  WarningCircleIcon as CircleAlert,
  type Icon,
} from "@phosphor-icons/react";
import { useRef, type ComponentProps, type ReactNode } from "react";
import { cx } from "@/lib/cx";
import type { DocumentDetail, DocumentSummary } from "./types";
import { isBusy } from "./use-ocr";

const looks = {
  main: "bg-cyan text-on-cyan hover:bg-cyan-light px-4 font-[650]",
  quiet: "text-soft inset-ring inset-ring-line hover:text-bright hover:inset-ring-edge px-3",
  bare: "text-soft hover:text-bright hover:bg-hover px-2",
};

/** The buttons of the OCR page are smaller than the shared ones, so the document gets the room. */
export function ToolButton({
  look = "quiet",
  className,
  ...props
}: ComponentProps<"button"> & { look?: keyof typeof looks }) {
  return (
    <button
      type="button"
      {...props}
      className={cx(
        "inline-flex h-10 shrink-0 items-center justify-center gap-2 rounded-md text-small font-medium whitespace-nowrap",
        "transition duration-200 ease-swiss active:scale-[0.98] disabled:pointer-events-none disabled:opacity-40",
        looks[look],
        className,
      )}
    />
  );
}

/** Opens the file window of the computer. */
export function FileButton({
  accept,
  onFiles,
  children,
  ...props
}: Omit<ComponentProps<typeof ToolButton>, "onClick"> & {
  accept?: string;
  onFiles: (files: File[]) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <ToolButton {...props} onClick={() => input.current?.click()}>
        {children}
      </ToolButton>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        accept={accept}
        onChange={(event) => {
          onFiles([...(event.target.files ?? [])]);
          event.target.value = ""; // the same file can be chosen again
        }}
      />
    </>
  );
}

const kindIcons: Record<DocumentSummary["kind"], Icon> = {
  pdf: FileText,
  image: FileImage,
  spreadsheet: FileSpreadsheet,
  word: FileText,
  presentation: Presentation,
  text: FileText,
};

export function KindIcon({
  kind,
  className,
}: {
  kind: DocumentSummary["kind"];
  className?: string;
}) {
  const Picture = kindIcons[kind];
  return <Picture aria-hidden className={cx("shrink-0", className)} />;
}

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`;

export const pagesOf = ({ kind, page_count }: DocumentSummary) =>
  page_count ? plural(page_count, kind === "spreadsheet" ? "sheet" : "page") : null;

/** Which pages have no result. Only an open document knows its pages. */
function failedPages(document: DocumentSummary | DocumentDetail) {
  const failed = ("pages" in document ? document.pages : [])
    .filter(({ status }) => status === "failed")
    .map((page) => page.page_number);
  if (!failed.length || failed.length > 6) return "Some pages could not be read";
  return failed.length === 1
    ? `Page ${failed[0]} could not be read`
    : `Pages ${failed.slice(0, -1).join(", ")} and ${failed.at(-1)} could not be read`;
}

/** How far the reading is, in words. */
export function StatusText({ document }: { document: DocumentSummary | DocumentDetail }) {
  const { status, page_count, pages_done } = document;
  if (isBusy(document)) {
    return (
      <span className="inline-flex items-center gap-1.75 text-cyan">
        <LoaderCircle aria-hidden className="size-[1.1em] animate-spin" />
        {status === "queued"
          ? "Waiting"
          : page_count && page_count > 1
            ? `Reading, ${pages_done} of ${page_count} done`
            : "Reading"}
      </span>
    );
  }
  if (status === "completed") return <span className="text-ok">Done</span>;
  return (
    <span className="inline-flex items-center gap-1.75 text-stop-soft">
      <CircleAlert aria-hidden className="size-[1.1em]" />
      {status === "partial" ? failedPages(document) : "Could not be read"}
    </span>
  );
}

/** A message in the middle of an empty area. */
export function Message({
  title,
  children,
  action,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="m-auto flex max-w-[26rem] flex-col items-center gap-3 p-6 text-center">
      <h2 className="heading text-[1.375rem]">{title}</h2>
      {children && <div className="text-small text-pretty text-soft">{children}</div>}
      {action && <div className="mt-2 flex flex-wrap justify-center gap-2.5">{action}</div>}
    </div>
  );
}
