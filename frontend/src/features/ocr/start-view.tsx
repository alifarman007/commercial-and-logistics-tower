"use client";

import {
  ArrowRightIcon as ArrowRight,
  FileArrowUpIcon as FileUp,
  TrashIcon as Trash2,
} from "@phosphor-icons/react";
import { useState } from "react";
import { PageHeader } from "@/components/ui/page-header";
import { dhakaTime } from "@/lib/clock";
import { cx } from "@/lib/cx";
import { deleteDocument } from "./api";
import { DocumentScan } from "./document-scan";
import { FileButton, KindIcon, pagesOf, StatusText, ToolButton } from "./parts";
import type { DocumentSummary, Health } from "./types";
import { useRecentDocuments, useService } from "./use-ocr";
import type { Uploads } from "./use-uploads";

/** Before a document is open: the place to upload one, and the ones that were read before. */
export function StartView({
  uploads,
  onOpen,
}: {
  uploads: Uploads;
  onOpen: (document: DocumentSummary) => void;
}) {
  return (
    <div className="overflow-x-clip page-x pt-7 pb-30 desk:pt-11 desk:pb-18">
      <div className="flex justify-between gap-x-[clamp(2.5rem,7vw,8rem)]">
        <div className="min-w-0 flex-1">
          <PageHeader title="OCR AI Agent">
            Upload a document and get it back as text, in the same structure. Everything stays where
            it was, and every field is one click away from your clipboard.
          </PageHeader>
          <DropZone uploads={uploads} />
        </div>
        <div className="hidden w-[min(20rem,38dvh)] shrink-0 pt-2 md:block desk:mr-[clamp(0rem,3vw,4rem)]">
          <DocumentScan />
        </div>
      </div>
      <RecentDocuments uploads={uploads} onOpen={onOpen} />
    </div>
  );
}

function DropZone({ uploads: { current, send } }: { uploads: Uploads }) {
  const service = useService();
  const accept = service?.rules?.file_types
    .map(({ extension }) => `.${extension.replace(/^\./, "")}`)
    .join(",");
  const limit = service?.rules?.max_upload_mb ?? 50;

  return (
    <section
      aria-label="Upload"
      className="relative overflow-hidden rounded-xl border-[1.5px] border-dashed border-edge bg-panel px-6 py-7 sm:px-9 sm:py-9"
    >
      {current ? (
        <div aria-live="polite">
          <h2 className="truncate heading text-[1.5rem]">{current.name}</h2>
          <p className="mt-2 text-small text-soft tabular-nums">
            {current.share < 1
              ? `Uploading, ${Math.round(current.share * 100)}%`
              : "Uploaded, opening it"}
            {current.waiting > 0 && `. ${current.waiting} more to go`}
          </p>
          <div className="mt-6 h-0.75 overflow-hidden rounded-full bg-line">
            <div
              className="h-full origin-left bg-cyan transition-transform duration-300"
              style={{ transform: `scaleX(${Math.max(current.share, 0.02)})` }}
            />
          </div>
        </div>
      ) : (
        <div className="flex flex-col items-start gap-x-8 gap-y-6 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="heading text-[1.5rem]">Drop a document here</h2>
            <p className="mt-2.5 max-w-[46ch] text-small text-pretty text-soft">
              PDF, photo or scan, Excel, Word, PowerPoint, CSV or text, up to {limit} MB. You can
              also paste a screenshot.
            </p>
          </div>
          <FileButton
            look="main"
            accept={accept}
            onFiles={send}
            className="h-12 px-5 text-body font-[650]"
          >
            <FileUp aria-hidden className="size-5" />
            Choose a file
          </FileButton>
        </div>
      )}
      {service && <ServiceNote health={service.health} refused={service.refused} />}
    </section>
  );
}

/** Says so before somebody uploads a file for nothing. */
function ServiceNote({ health, refused }: { health: Health | null; refused: string | null }) {
  const note =
    refused ??
    (!health
      ? "The OCR service is not running. This page connects by itself as soon as the backend is started."
      : health.status !== "ok"
        ? "The OCR service has a problem at the moment. Uploads may have to wait."
        : !health.azure_configured
          ? "Scans and photos cannot be read yet, because Azure is not set up in the backend."
          : null);
  return note && <p className="mt-5 text-small text-stop-soft">{note}</p>;
}

function RecentDocuments({
  uploads,
  onOpen,
}: {
  uploads: Uploads;
  onOpen: (document: DocumentSummary) => void;
}) {
  const [limit, setLimit] = useState(8);
  const { value, reload } = useRecentDocuments(limit, uploads.finished);
  if (!value?.items.length) return null;

  return (
    <section className="mt-12">
      <h2 className="mb-4 heading text-[1.3125rem]">Recent documents</h2>
      <ul className="border-b border-line">
        {value.items.map((document, index) => (
          <RecentDocument
            key={document.id}
            document={document}
            order={index}
            onOpen={() => onOpen(document)}
            onDeleted={reload}
          />
        ))}
      </ul>
      {value.total > value.items.length && (
        <ToolButton look="quiet" className="mt-5" onClick={() => setLimit(limit + 24)}>
          Show more
        </ToolButton>
      )}
    </section>
  );
}

function RecentDocument({
  document,
  order,
  onOpen,
  onDeleted,
}: {
  document: DocumentSummary;
  order: number;
  onOpen: () => void;
  onDeleted: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const { day, minute } = dhakaTime(new Date(document.created_at));

  const remove = () => {
    void deleteDocument(document.id)
      .catch(() => null)
      .then(onDeleted);
  };

  return (
    <li
      className="group flex animate-rise items-center gap-3 border-t border-line"
      style={{ animationDelay: `${Math.min(order * 28, 300)}ms` }}
    >
      <button
        type="button"
        onClick={onOpen}
        className="grid min-w-0 flex-1 grid-cols-[auto_minmax(0,1fr)] items-center gap-x-4 gap-y-0.5 rounded-md py-3.5 text-left md:grid-cols-[auto_minmax(0,1fr)_8rem_9rem_15rem_auto]"
      >
        <KindIcon kind={document.kind} className="row-span-2 size-6 text-dim md:row-span-1" />
        <b className="truncate text-body font-[620] transition-colors group-hover:text-cyan">
          {document.filename}
        </b>
        <span className="hidden text-small text-dim md:block">{pagesOf(document)}</span>
        <span className="hidden text-small text-dim tabular-nums md:block">
          {day}, {minute}
        </span>
        <span className="text-small max-md:col-start-2">
          <StatusText document={document} />
        </span>
        <ArrowRight
          aria-hidden
          className="hidden size-5 text-dim transition duration-250 ease-swiss group-hover:translate-x-1 group-hover:text-cyan md:block"
        />
      </button>
      {asking ? (
        <span className="flex items-center gap-1.5">
          <ToolButton className="text-stop-soft" onClick={remove}>
            Delete
          </ToolButton>
          <ToolButton look="bare" onClick={() => setAsking(false)}>
            Keep
          </ToolButton>
        </span>
      ) : (
        <ToolButton
          look="bare"
          aria-label={`Delete ${document.filename}`}
          onClick={() => setAsking(true)}
          className={cx(
            "w-10 text-dim",
            // Touch screens cannot hover, so there it is always visible.
            "md:group-hover:opacity-100 md:focus-visible:opacity-100 [@media(hover:hover)]:md:opacity-0",
          )}
        >
          <Trash2 aria-hidden className="size-4.5" />
        </ToolButton>
      )}
    </li>
  );
}
