"use client";

import { XIcon as X } from "@phosphor-icons/react";
import { useSearchParams } from "next/navigation";
import { replaceQuery } from "@/lib/query";
import { DocumentView } from "./document-view";
import { ToolButton } from "./parts";
import { StartView } from "./start-view";
import { useDroppedFiles, useUploads } from "./use-uploads";

/** Opening and closing a document is a step that the back button of the browser can undo. */
function show(id: string | null) {
  const { pathname, search } = window.location;
  if (id || search) window.history.pushState(null, "", id ? `${pathname}?doc=${id}` : pathname);
}

/** The whole OCR page. The open document and its page are in the address. */
export function OcrWorkspace() {
  const params = useSearchParams();
  const id = params.get("doc");
  const uploads = useUploads((document) => show(document?.id ?? null));
  const dropping = useDroppedFiles(uploads.send);

  return (
    <>
      {id ? (
        <DocumentView
          key={id}
          id={id}
          page={Number(params.get("page")) || 1}
          uploads={uploads}
          onPage={(page) => replaceQuery({ page: page > 1 ? String(page) : null })}
          onClose={() => show(null)}
        />
      ) : (
        <StartView uploads={uploads} onOpen={(document) => show(document.id)} />
      )}

      {uploads.problems.length > 0 && (
        <div
          role="alert"
          className="fixed bottom-24 left-1/2 z-40 flex w-[min(34rem,calc(100vw-1.5rem))] -translate-x-1/2 animate-rise items-start gap-3 rounded-xl bg-raised py-3 pr-2 pl-5 shadow-[0_30px_60px_-16px_var(--color-shade)] inset-ring inset-ring-line desk:bottom-6"
        >
          <ul className="min-w-0 flex-1 py-1.5 text-small break-words text-stop-soft">
            {uploads.problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
          <ToolButton look="bare" className="w-9" aria-label="Close" onClick={uploads.dismiss}>
            <X aria-hidden className="size-4.5" />
          </ToolButton>
        </div>
      )}

      {dropping && (
        <div className="pointer-events-none fixed inset-0 z-50 flex bg-page/80 p-4 backdrop-blur-xs">
          <div className="flex flex-1 items-center justify-center rounded-xl border-2 border-dashed border-cyan">
            <p className="heading text-[clamp(1.5rem,4vw,2.5rem)]">Drop it, the agent reads it</p>
          </div>
        </div>
      )}
    </>
  );
}
