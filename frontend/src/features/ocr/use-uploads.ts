import { useEffect, useEffectEvent, useState, useSyncExternalStore } from "react";
import { getRules, isOffline, OcrError, uploadDocument } from "./api";
import type { DocumentDetail, UploadRules } from "./types";

export type Uploads = {
  /** The file that is being sent, and how much of it, from 0 to 1. */
  current: { name: string; share: number; waiting: number } | null;
  /** Why files were not accepted, and fields not sent. */
  problems: string[];
  /** Grows with every finished upload. */
  finished: number;
  send: (files: File[]) => void;
  dismiss: () => void;
};

const extensionOf = (name: string) => /\.[^.]+$/.exec(name)?.[0].toLowerCase() ?? "";

function problemWith(file: File, rules: UploadRules) {
  const extension = extensionOf(file.name);
  const known = rules.file_types.some((type) => sameExtension(type.extension, extension));
  if (!known) return `${file.name}: this kind of file cannot be read.`;
  if (file.size > rules.max_upload_mb * 1024 * 1024) {
    return `${file.name} is larger than ${rules.max_upload_mb} MB.`;
  }
  return file.size ? null : `${file.name} is empty.`;
}

const sameExtension = (one: string, other: string) =>
  one.replace(/^\./, "").toLowerCase() === other.replace(/^\./, "");

type Sent = (document: DocumentDetail | null) => void;
type State = Pick<Uploads, "current" | "problems" | "finished"> & {
  /** Fields that did not arrive, although their document is no longer open. */
  unsent: string[];
};

// Outside of the page, because uploads go on while somebody looks at another tab of the app.
const initial: State = { current: null, problems: [], finished: 0, unsent: [] };
let state = initial;
let page: Sent | null = null;
const listeners = new Set<() => void>();

function change(next: Partial<State>) {
  state = { ...state, ...next };
  listeners.forEach((notify) => notify());
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => listeners.delete(notify);
}

/** The message stays until somebody closes it, also when files are uploaded in the meantime. */
export const tellUnsent = (problem: string) =>
  change({ unsent: [...new Set([...state.unsent, problem])] });

async function send(files: File[]) {
  const [first] = files;
  if (!first) return;
  if (state.current) {
    change({
      problems: ["Another upload is still running. Please try again when it is finished."],
    });
    return;
  }
  const failed: string[] = [];
  const sent: DocumentDetail[] = [];
  change({ current: { name: first.name, share: 0, waiting: files.length - 1 }, problems: [] });
  const rules = await getRules().catch(() => null); // without them the service itself decides
  for (const [index, file] of files.entries()) {
    const problem = rules && problemWith(file, rules);
    if (problem) {
      failed.push(problem);
      continue;
    }
    const show = (share: number) =>
      change({ current: { name: file.name, share, waiting: files.length - index - 1 } });
    show(0);
    try {
      sent.push(await uploadDocument(file, show));
      change({ finished: state.finished + 1 });
    } catch (error) {
      if (error instanceof OcrError && isOffline(error)) {
        failed.push(error.message);
        break;
      }
      failed.push(`${file.name}: ${error instanceof Error ? error.message : "not accepted."}`);
    }
  }
  change({ current: null, problems: failed });
  if (sent.length) page?.(sent.length === 1 ? sent[0]! : null);
}

/**
 * Sends files one after another. `onSent` gets the document, or null when there were several. It is
 * not called when somebody has gone to another tab of the app in the meantime.
 */
export function useUploads(onSent: Sent): Uploads {
  const uploads = useSyncExternalStore(
    subscribe,
    () => state,
    () => initial,
  );
  const tell = useEffectEvent(onSent);
  useEffect(() => {
    const here: Sent = (document) => tell(document);
    page = here;
    return () => {
      if (page === here) page = null;
    };
  }, []);
  return {
    ...uploads,
    problems: [...uploads.unsent, ...uploads.problems],
    send: (files) => void send(files),
    dismiss: () => change({ problems: [], unsent: [] }),
  };
}

/** Files that are dropped anywhere on the page, or pasted. True while some are dragged over it. */
export function useDroppedFiles(onFiles: (files: File[]) => void) {
  const [over, setOver] = useState(false);
  const take = useEffectEvent((files: FileList | undefined) => {
    if (files?.length) onFiles([...files]);
  });

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const withFiles = (handle: (event: DragEvent) => void) => (event: DragEvent) => {
      if (!event.dataTransfer?.types.includes("Files")) return;
      event.preventDefault();
      handle(event);
    };
    // Browsers send "dragover" again and again while files are over the page. When it stops, they are
    // gone. "dragleave" does not tell reliably, for example when dragging is stopped with Escape.
    const move = withFiles(() => {
      setOver(true);
      clearTimeout(timer);
      timer = setTimeout(() => setOver(false), 700);
    });
    const drop = withFiles((event) => {
      clearTimeout(timer);
      setOver(false);
      take(event.dataTransfer?.files);
    });
    const paste = (event: ClipboardEvent) => take(event.clipboardData?.files);

    window.addEventListener("dragenter", move);
    window.addEventListener("dragover", move);
    window.addEventListener("drop", drop);
    window.addEventListener("paste", paste);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("dragenter", move);
      window.removeEventListener("dragover", move);
      window.removeEventListener("drop", drop);
      window.removeEventListener("paste", paste);
    };
  }, []);

  return over;
}
