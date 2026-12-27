import { useEffect, useEffectEvent, useState } from "react";
import {
  getDocument,
  getHealth,
  getPage,
  getRules,
  isGone,
  isOffline,
  listDocuments,
  OcrError,
} from "./api";
import type { DocumentDetail, DocumentSummary, PageLayout, PageSummary } from "./types";

export const isBusy = ({ status }: DocumentSummary) =>
  status === "queued" || status === "processing";

export const toOcrError = (error: unknown) =>
  error instanceof OcrError ? error : new OcrError("unknown", "Something went wrong.");

/**
 * Loads something, and asks again after `pause` milliseconds. With null it is final, until `trigger`
 * changes.
 */
function usePolled<T>(
  key: string,
  load: (signal: AbortSignal) => Promise<T>,
  pause: (value: T) => number | null,
  trigger = "",
) {
  const [state, setState] = useState<{ key: string; value: T | null; error: OcrError | null }>();
  const [round, setRound] = useState(0);
  const ask = useEffectEvent(load);
  const pauseAfter = useEffectEvent(pause);

  useEffect(() => {
    const stop = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const run = async () => {
      let wait: number | null;
      try {
        const value = await ask(stop.signal);
        if (stop.signal.aborted) return;
        setState({ key, value, error: null });
        wait = pauseAfter(value);
      } catch (reason) {
        if (stop.signal.aborted) return;
        const error = toOcrError(reason);
        const gone = isGone(error);
        setState((old) => ({ key, value: old?.key === key && !gone ? old.value : null, error }));
        wait = gone ? null : 3000;
      }
      if (wait !== null) timer = setTimeout(run, wait);
    };
    void run();
    return () => {
      stop.abort();
      clearTimeout(timer);
    };
  }, [key, round, trigger]);

  const current = state?.key === key ? state : null;
  return {
    value: current?.value ?? null,
    error: current?.error ?? null,
    reload: () => setRound((count) => count + 1),
  };
}

export const useDocument = (id: string) =>
  usePolled(
    id,
    (signal) => getDocument(id, signal),
    (document) => (isBusy(document) ? 1000 : null),
  );

/** The list stays fresh, because colleagues upload documents too. */
export const useRecentDocuments = (limit: number, trigger: number) =>
  usePolled(
    "recent",
    (signal) => listDocuments(limit, signal),
    ({ items }) => (items.some(isBusy) ? 1500 : 8000),
    `${limit}-${trigger}`,
  );

/** Whether the service runs, and what it accepts. Asks until everything is fine. */
export const useService = () =>
  usePolled(
    "service",
    async (signal) => {
      let refused: string | null = null; // the service runs, but does not accept this app
      const [health, rules] = await Promise.all([
        getHealth(signal).catch(() => null),
        getRules(signal).catch((reason: unknown) => {
          const error = toOcrError(reason);
          if (!isOffline(error)) refused = error.message;
          return null;
        }),
      ]);
      return { health, rules, refused };
    },
    ({ health, rules }) => (health?.status === "ok" && rules ? null : 4000),
  ).value;

/** The content of a page. While a newer version loads, the one before stays. */
export function usePage(document: DocumentDetail | null, page: PageSummary | undefined) {
  const place = document && page ? `${document.id}/${page.page_number}` : null;
  // The address of the picture changes with every result. Spreadsheets have none, but a status.
  const version = page?.has_layout
    ? [place, page.status, page.image_url, document?.started_at].join("|")
    : null;
  const [state, setState] = useState<{
    place: string;
    version: string;
    layout: PageLayout | null;
    error: OcrError | null;
  }>();
  const [round, setRound] = useState(0);
  const id = document?.id;
  const number = page?.page_number;

  useEffect(() => {
    if (!version || !place || !id || !number) return;
    const stop = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    getPage(id, number, stop.signal)
      .then(({ layout }) => setState({ place, version, layout, error: null }))
      .catch((reason: unknown) => {
        if (stop.signal.aborted) return;
        const error = toOcrError(reason);
        setState({ place, version, layout: null, error });
        if (isOffline(error)) timer = setTimeout(() => setRound((count) => count + 1), 3000);
      });
    return () => {
      stop.abort();
      clearTimeout(timer);
    };
  }, [id, number, place, version, round]);

  const current = version && state?.place === place ? state : null;
  return {
    layout: current?.layout ?? null,
    /** There is a result, but it is still on its way. */
    loading: version !== null && !current,
    error: current?.error ?? null,
    retry: () => setRound((count) => count + 1),
  };
}

/** The time in milliseconds, once a second while `active`. */
export function useNow(active: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [active]);
  return now;
}
