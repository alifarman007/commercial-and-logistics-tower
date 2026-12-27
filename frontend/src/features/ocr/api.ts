import type {
  DocumentDetail,
  DocumentField,
  DocumentSummary,
  Health,
  PageLayout,
  ServiceError,
  UploadRules,
} from "./types";

const BASE = "/api/ocr";

/** The service gives addresses of its own. The browser reaches them through this app. */
export const serviceUrl = (path: string) => path.replace(/^\/api\/v1/, BASE);

const at = (id: string) => `/documents/${encodeURIComponent(id)}`;

export const exportUrl = (id: string, what: "html" | "text" | "file") => `${BASE}${at(id)}/${what}`;

export class OcrError extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

const OFFLINE = "service_offline";

export const isOffline = (error: OcrError | null) => error?.code === OFFLINE;

/** The document was deleted, or the address is wrong. Asking again does not help. */
export const isGone = (error: OcrError | null) =>
  error !== null && ["document_not_found", "invalid_request", "not_found"].includes(error.code);

function errorFrom(body: unknown) {
  const { error } = (body ?? {}) as { error?: ServiceError };
  return error
    ? new OcrError(error.code, error.message)
    : new OcrError("unknown", "Something went wrong. Please try again.");
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(BASE + path, { cache: "no-store", ...init });
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new OcrError(OFFLINE, "The app does not answer. Please check your connection.");
  }
  if (!response.ok) throw errorFrom(await response.json().catch(() => null));
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export const getRules = (signal?: AbortSignal) => call<UploadRules>("/upload-rules", { signal });

/** null when the service is not running. It answers with 503 while something is wrong. */
export async function getHealth(signal?: AbortSignal): Promise<Health | null> {
  const response = await fetch(`${BASE}/health`, { cache: "no-store", signal });
  return response.ok || response.status === 503 ? ((await response.json()) as Health) : null;
}

const MOST = 200; // documents that the service lists at once

/** The newest documents, and how many there are in all. */
export async function listDocuments(limit: number, signal?: AbortSignal) {
  const items = new Map<string, DocumentSummary>(); // a new upload moves the others to later parts
  let total = 0;
  for (let offset = 0; offset < limit; offset += MOST) {
    const query = `limit=${Math.min(MOST, limit - offset)}&offset=${offset}`;
    const part = await call<{ items: DocumentSummary[]; total: number }>(`/documents?${query}`, {
      signal,
    });
    part.items.forEach((item) => items.set(item.id, item));
    total = part.total;
    if (offset + MOST >= total) break;
  }
  return { items: [...items.values()], total };
}

export const getDocument = (id: string, signal?: AbortSignal) =>
  call<DocumentDetail>(at(id), { signal });

export const getPage = (id: string, page: number, signal?: AbortSignal) =>
  call<{ layout: PageLayout | null }>(`${at(id)}/pages/${page}`, { signal });

export const deleteDocument = (id: string) => call<void>(at(id), { method: "DELETE" });

/**
 * Reads everything again, or one page together with those that failed. `vision` reads the picture of
 * a page, also when the file has text of its own.
 */
export const readAgain = (id: string, mode: "auto" | "vision", page?: number) =>
  call<DocumentDetail>(`${at(id)}/reprocess?ocr_mode=${mode}${page ? `&page=${page}` : ""}`, {
    method: "POST",
  });

/**
 * Passes fields on to the connected system, as JSON. Their content goes along, because the service
 * only sends what is still the same there.
 */
export const sendFields = (id: string, fields: { page: number; field: DocumentField }[]) =>
  call<{ sent_at: string }>(`${at(id)}/send`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      fields: fields.map(({ page, field: { id, key, label, value } }) => ({
        page,
        id,
        key,
        label,
        value,
      })),
    }),
  });

/** What to say when `sendFields` failed. Sometimes only the answer got lost, and the fields arrived. */
export function unsentNote({ code, message }: OcrError) {
  // Something between this app and the browser answered, so there is no better reason.
  if (code === "unknown") {
    return "Not sure if it was sent. Please check with the receiver before you send again.";
  }
  const maybe = ["receiver_no_answer", OFFLINE, "internal_error"].includes(code);
  return `${maybe ? "Not sure if it was sent." : "Not sent."} ${message}`;
}

/** Sends one file. `onProgress` gets the part that has been sent, from 0 to 1. */
export function uploadDocument(file: File, onProgress: (share: number) => void) {
  return new Promise<DocumentDetail>((resolve, reject) => {
    const request = new XMLHttpRequest(); // fetch cannot tell how much has been sent
    request.open("POST", `${BASE}/documents`);
    request.responseType = "json";
    request.upload.onprogress = ({ loaded, total }) => onProgress(total ? loaded / total : 0);
    request.onload = () =>
      request.status < 300
        ? resolve(request.response as DocumentDetail)
        : reject(errorFrom(request.response));
    request.onerror = () => reject(new OcrError(OFFLINE, "The upload was interrupted."));
    const form = new FormData();
    form.append("file", file, file.name);
    request.send(form);
  });
}
