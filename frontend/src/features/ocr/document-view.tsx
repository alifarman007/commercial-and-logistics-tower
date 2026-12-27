"use client";

import {
  ArrowCounterClockwiseIcon as RotateCcw,
  ArrowLeftIcon as ArrowLeft,
  CaretLeftIcon as ChevronLeft,
  CaretRightIcon as ChevronRight,
  CopyIcon,
  DotsThreeVerticalIcon as EllipsisVertical,
  DownloadSimpleIcon as Download,
  FileArrowUpIcon as FileUp,
  HighlighterIcon as Highlighter,
  MinusIcon as Minus,
  PlusIcon as Plus,
  WarningIcon as TriangleAlert,
} from "@phosphor-icons/react";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type UIEvent,
} from "react";
import { Popover } from "@/components/shell/popover";
import { cx } from "@/lib/cx";
import { prefersCalm } from "@/lib/media";
import { deleteDocument, exportUrl, isGone, isOffline, readAgain, serviceUrl } from "./api";
import { copy, fieldsCopy, type Copy } from "./copy";
import { FieldList } from "./field-list";
import ocr from "./ocr.module.css";
import { PageView } from "./page-view";
import { FileButton, KindIcon, Message, pagesOf, plural, StatusText, ToolButton } from "./parts";
import { SelectionBar } from "./selection-bar";
import { BlankSheet, Sheet } from "./sheet";
import { isDoubtful, targetsOf, type Target } from "./targets";
import type { Box, DocumentDetail, PageLayout, PageSummary } from "./types";
import { isBusy, useDocument, useNow, usePage } from "./use-ocr";
import { useSelection } from "./use-selection";
import type { Uploads } from "./use-uploads";

type Side = "source" | "result";
type View = "document" | "fields" | "text";

const A4 = { width: 595, height: 842 };
const POINT = 96 / 72; // pixels of one unit at 100%
const zooms = [0.5, 0.67, 0.8, 1, 1.25, 1.5, 2, 3, 4];

/** The uploaded document on the left and what was read on the right, page by page. */
export function DocumentView({
  id,
  page: wanted,
  uploads,
  onPage,
  onClose,
}: {
  id: string;
  page: number;
  uploads: Uploads;
  onPage: (page: number) => void;
  onClose: () => void;
}) {
  const { value: document, error, reload } = useDocument(id);
  const page = document?.pages.find((item) => item.page_number === wanted) ?? document?.pages[0];
  const { layout, loading, error: pageError, retry } = usePage(document, page);
  const targets = useMemo(() => (layout ? targetsOf(layout) : []), [layout]);
  const trust = useMemo(() => layout && trustIn(layout, targets), [layout, targets]);
  const selection = useSelection(id, document, layout, reload);

  const [view, setView] = useState<View>("document");
  const [side, setSide] = useState<Side>("result"); // phones show one side at a time
  const [marks, setMarks] = useState(true);
  const [pointed, setPointed] = useState<{ target: Target; from: Side | "list" } | null>(null);
  const [awaited, setAwaited] = useState<number | null>(null); // its result appears with an animation
  const { said, say } = useSaid();
  const panes = usePanes(page, side, view === "document");
  const { scale } = panes;

  if (error && !document) {
    const gone = isGone(error);
    return (
      <div className="flex min-h-[70dvh]">
        <Message
          title={gone ? "This document is not here" : "The OCR service does not answer"}
          action={
            <>
              {!gone && <ToolButton onClick={reload}>Try again</ToolButton>}
              <ToolButton onClick={onClose}>All documents</ToolButton>
            </>
          }
        >
          {gone
            ? "It was deleted, or the address is not complete."
            : `${isOffline(error) ? "It is not running." : error.message} As soon as it works again, the document opens by itself.`}
        </Message>
      </div>
    );
  }

  const reading = page ? page.status === "pending" : !document || isBusy(document);
  if (page && reading && !layout && awaited !== page.page_number) setAwaited(page.page_number);
  const active = pointed && targets.includes(pointed.target) ? pointed.target : null;

  const point = (from: Side | "list") => (target: Target | null) => {
    setPointed(target && { target, from });
    if (target && from === "list") panes.bringIntoView(target.box);
  };
  const copyNamed = async (content: Copy, name: string, doubtful = false) => {
    const done = await copy(content);
    const words = name.replace(/\s+/g, " ");
    const short = words.length > 42 ? `${words.slice(0, 40)}…` : words;
    const advice = doubtful ? ". The AI was not sure, please compare" : "";
    say(done ? `${short} copied${advice}` : "The browser did not allow copying");
    return done;
  };
  const copyTarget = ({ label, text, doubtful }: Target) =>
    void copyNamed({ text }, label ?? text, doubtful);
  const copySelected = () => {
    const fields = selection.selected.map(({ field }) => field);
    const doubtful = fields.some(({ confidence }) => isDoubtful(confidence));
    return copyNamed(fieldsCopy(fields), plural(fields.length, "field"), doubtful);
  };
  const again = async (mode: "auto" | "vision", only?: number) => {
    setPointed(null);
    try {
      selection.keepRead(await readAgain(id, mode, only));
    } catch (reason) {
      say(reason instanceof Error ? reason.message : "That did not work");
    }
    reload(); // also after an error, because a colleague may have started it already
  };
  const remove = async () => {
    try {
      await deleteDocument(id);
      const open = new URLSearchParams(window.location.search).get("doc");
      if (open === id) onClose(); // or somebody has opened another one in the meantime
    } catch (reason) {
      say(reason instanceof Error ? reason.message : "That did not work");
    }
  };

  const againHere = () => void again(document?.ocr_mode ?? "auto", page?.page_number);

  const notes = layout?.warnings.slice() ?? [];
  // The file itself broke off, so there are no pages that could say why they are missing.
  if (document?.status === "partial" && !document.pages.some(({ status }) => status === "failed")) {
    if (document.error) notes.unshift(document.error.message);
  }

  const ticked = new Set(
    selection.selected.flatMap((item) => (item.page === layout?.page_number ? item.field.id : [])),
  );
  const { state } = selection.delivery ?? {};
  const barShows =
    view === "fields" || selection.selected.length > 0 || state === "sending" || state === "failed";

  const size = page ?? A4;
  const sheet = {
    width: size.width,
    height: size.height,
    scale,
    targets,
    active,
    ticked,
    onCopy: copyTarget,
  };

  return (
    <div
      className={cx(
        "relative flex h-[calc(100dvh-3.75rem)] flex-col gap-3.5 px-[clamp(0.75rem,1.7vw,1.75rem)] pt-4 pb-24 desk:h-dvh desk:py-5",
        barShows ? "min-h-150 md:min-h-130 desk:min-h-110" : "min-h-110", // low windows scroll
      )}
    >
      <header className="relative z-10 flex items-center gap-3 sm:gap-4">
        <ToolButton
          aria-label="All documents"
          title="All documents"
          className="w-10"
          onClick={onClose}
        >
          <ArrowLeft aria-hidden className="size-5" />
        </ToolButton>
        <div className="min-w-0 flex-1">
          <h1 className="truncate heading text-[1.375rem]" title={document?.filename}>
            {document?.filename ?? "Opening the document"}
          </h1>
          <StatusLine document={document} layout={layout} offline={isOffline(error)} />
        </div>
        <Menus document={document} onAgain={again} onDelete={remove} />
        <FileButton
          look="main"
          onFiles={uploads.send}
          disabled={uploads.current !== null}
          aria-label="Upload another document"
        >
          <FileUp aria-hidden className="size-4.5" />
          <span className="max-md:hidden">
            {uploads.current
              ? `Uploading ${Math.round(uploads.current.share * 100)}%`
              : "New document"}
          </span>
        </FileButton>
      </header>

      <Switch
        label="Side"
        className="md:hidden"
        value={side}
        onChange={setSide}
        options={[
          ["source", "Your document"],
          ["result", "OCR result"],
        ]}
      />

      <div className="relative grid min-h-0 flex-1 gap-3.5 md:grid-cols-2">
        <Pane
          label="Your document"
          hidden={side !== "source"}
          header={
            <h2 className="flex min-w-0 items-center gap-2.5 text-small font-[620]">
              {document && <KindIcon kind={document.kind} className="size-4.5 text-dim" />}
              <span className="truncate">Your document</span>
            </h2>
          }
          bodyRef={panes.attachSource}
          onScroll={panes.follow}
          onLead={panes.lead}
        >
          {!page ? (
            <BlankSheet {...A4} scale={scale} />
          ) : page.image_url ? (
            <Sheet
              {...sheet}
              tip={pointed?.from === "source"}
              marks={false}
              reading={reading && !layout}
              onPoint={point("source")}
            >
              <SourcePicture
                key={page.image_url}
                src={serviceUrl(page.image_url)}
                alt={`Page ${page.page_number} of the uploaded document`}
                className={cx("size-full max-w-none", active && "cursor-copy")}
              />
            </Sheet>
          ) : layout ? (
            <Sheet
              {...sheet}
              tip={pointed?.from === "source"}
              marks={false}
              onPoint={point("source")}
            >
              <Scaled layout={layout} scale={scale} />
            </Sheet>
          ) : (
            <BlankSheet {...size} scale={scale} />
          )}
        </Pane>

        <Pane
          label="OCR result"
          hidden={side !== "result"}
          header={
            <>
              <Switch
                label="Show"
                value={view}
                onChange={setView}
                options={[
                  ["document", "Document"],
                  ["fields", "Fields", layout?.fields.length],
                  ["text", "Text"],
                ]}
              />
              <span className="ml-auto flex items-center gap-1">
                {view === "document" && (
                  <ToolButton
                    look="bare"
                    aria-pressed={marks}
                    title={marks ? "Hide the marks" : "Show where the fields are"}
                    aria-label="Field marks"
                    onClick={() => setMarks(!marks)}
                    disabled={!targets.some((target) => target.marked)}
                    className="w-9 aria-pressed:text-cyan"
                  >
                    <Highlighter aria-hidden className="size-4.5" />
                  </ToolButton>
                )}
                {view !== "fields" && (
                  <ToolButton
                    look="bare"
                    title="Copy the text of the whole page"
                    aria-label="Copy the text of the page"
                    disabled={!layout?.text}
                    onClick={() => layout && void copyNamed({ text: layout.text }, "The page")}
                    className="w-9"
                  >
                    <CopyIcon aria-hidden className="size-4.5" />
                  </ToolButton>
                )}
              </span>
            </>
          }
          bodyRef={panes.attachResult}
          onScroll={panes.follow}
          onLead={panes.lead}
        >
          {layout && view === "fields" ? (
            <FieldList
              layout={layout}
              targets={targets}
              pending={reading}
              ticked={ticked}
              locked={page?.status !== "completed" || state === "sending"}
              onSelect={selection.select}
              onPoint={point("list")}
              onCopy={copyNamed}
            />
          ) : layout && view === "text" ? (
            <pre className="w-max min-w-full font-mono text-small leading-relaxed whitespace-pre text-soft">
              {layout.text || "This page has no text."}
            </pre>
          ) : layout ? (
            <Sheet
              {...sheet}
              tip={pointed?.from === "result"}
              marks={marks}
              onPoint={point("result")}
            >
              <div
                key={layout.page_number}
                className={cx("size-full", awaited === layout.page_number && ocr.reveal)}
              >
                <Scaled layout={layout} scale={scale} />
              </div>
            </Sheet>
          ) : (
            <BlankSheet {...size} scale={scale}>
              <Waiting
                document={document}
                page={page}
                problem={pageError?.message ?? page?.error?.message ?? document?.error?.message}
                reading={reading}
                loading={loading}
                onRetry={pageError ? retry : undefined}
                onAgain={againHere}
              />
            </BlankSheet>
          )}
        </Pane>

        <p
          role="status"
          className={cx(
            "pointer-events-none absolute bottom-3 left-1/2 z-40 w-max max-w-full -translate-x-1/2 rounded-[1.25rem] bg-ink px-4.5 py-2 text-center text-small font-[620] text-balance text-page shadow-[0_20px_50px_-10px_var(--color-shade)] transition duration-300 ease-swiss",
            said ? "opacity-100" : "translate-y-2 opacity-0",
          )}
        >
          {said}
        </p>
      </div>

      {barShows && (
        <SelectionBar selection={selection} page={page?.page_number} onCopy={copySelected} />
      )}

      {notes.length > 0 && (
        <Notes
          notes={notes}
          onAgain={
            document && !isBusy(document) && notes.some((note) => /try again/i.test(note))
              ? againHere
              : undefined
          }
        />
      )}

      <footer className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 text-small text-dim desk:flex-nowrap">
        <Pager document={document} page={page} onPage={onPage} />
        <p className="min-w-0 max-desk:order-first max-desk:w-full desk:truncate">{trust}</p>
        <Zoom
          value={panes.zoom}
          percent={Math.round((scale / POINT) * 100)}
          onChange={panes.changeZoom}
        />
      </footer>
    </div>
  );
}

/** Where the text comes from, and how far one can trust it. */
function trustIn({ source, elements }: PageLayout, targets: Target[]) {
  const unsure = targets.filter(({ marked, doubtful }) => marked && doubtful).length;
  if (unsure) {
    const places = unsure === 1 ? "one place" : `${unsure} places`;
    return `The AI was not sure about ${places}. Please compare what is marked in red.`;
  }
  if (source === "vision") {
    return "The AI read this from the picture. Please compare important numbers.";
  }
  const readPictures = elements.some((element) =>
    element.type === "text"
      ? element.confidence !== null
      : element.type === "image" && element.text,
  );
  return readPictures
    ? "This text comes straight from the file. The AI only read the words inside pictures."
    : "This text comes straight from the file, so it is exact.";
}

/* ---------- Behaviour ---------- */

/** A short message that goes away by itself. */
function useSaid() {
  const [said, setSaid] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  const say = (text: string) => {
    clearTimeout(timer.current);
    setSaid(text);
    timer.current = setTimeout(() => setSaid(""), text.length > 50 ? 4500 : 1800);
  };
  return { said, say };
}

const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

/**
 * Size and scrolling of both sides. At zoom 1 the page fills its side, as long as it stays readable.
 * While both show the page they scroll together, and the one under the pointer leads.
 */
function usePanes(page: PageSummary | undefined, side: Side, together: boolean) {
  const [room, setRoom] = useState(0);
  const [zoom, setZoom] = useState(1);
  const source = useRef<HTMLDivElement>(null);
  const result = useRef<HTMLDivElement>(null);
  const leader = useRef<HTMLElement>(null);
  const fit = clamp((room || 480) / (page?.width ?? A4.width), 0.5, 2);
  const scale = fit * zoom;
  const number = page?.page_number;

  /** How far the page is scrolled. A side that comes into view goes there too. */
  const place = useRef({ left: 0, top: 0 });
  useLayoutEffect(() => {
    place.current = { left: 0, top: 0 };
    result.current?.scrollTo(0, 0);
  }, [number]);
  useLayoutEffect(() => {
    source.current?.scrollTo(place.current);
    if (together) result.current?.scrollTo(place.current);
  }, [number, side, together]);

  /** The point of the page that stays in the middle while its size changes. */
  const middle = useRef<{ x: number; y: number } | null>(null);
  const changeZoom = (next: number) => {
    const pane = source.current?.clientWidth ? source.current : result.current;
    if (pane) {
      middle.current = {
        x: (place.current.left + pane.clientWidth / 2) / scale,
        y: (place.current.top + pane.clientHeight / 2) / scale,
      };
    }
    setZoom(next);
  };
  useLayoutEffect(() => {
    const point = middle.current;
    if (!point) return;
    middle.current = null;
    for (const pane of [source.current, together ? result.current : null]) {
      pane?.scrollTo(
        point.x * scale - pane.clientWidth / 2,
        point.y * scale - pane.clientHeight / 2,
      );
    }
  }, [scale, together]);

  // Both sides are equally wide, but on phones only one of them is shown and has a width.
  const measure = useCallback((node: HTMLDivElement) => {
    const observer = new ResizeObserver(([entry]) => {
      const width = entry?.contentRect.width ?? 0;
      if (width) setRoom(width);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const attachSource = useCallback(
    (node: HTMLDivElement) => {
      source.current = node;
      return measure(node);
    },
    [measure],
  );
  const attachResult = useCallback(
    (node: HTMLDivElement) => {
      result.current = node;
      return measure(node);
    },
    [measure],
  );

  const lead = (node: HTMLElement) => {
    leader.current = node;
  };
  const follow = (event: UIEvent<HTMLDivElement>) => {
    const from = event.currentTarget;
    if (!together && from !== source.current) return; // it shows a list
    place.current = { left: from.scrollLeft, top: from.scrollTop };
    if (!together || (leader.current && leader.current !== from)) return;
    const to = from === source.current ? result.current : source.current;
    to?.scrollTo(from.scrollLeft, from.scrollTop);
  };
  /** Scrolls the source to a place that is out of sight. */
  const bringIntoView = (box: Box) => {
    const pane = source.current;
    if (!pane) return;
    const top = box.y * scale;
    if (top > pane.scrollTop + 20 && top < pane.scrollTop + pane.clientHeight - 80) return;
    lead(pane);
    const behavior = prefersCalm() ? "auto" : "smooth";
    pane.scrollTo({ top: top - pane.clientHeight / 3, behavior });
  };

  return { scale, zoom, changeZoom, attachSource, attachResult, lead, follow, bringIntoView };
}

/* ---------- Parts ---------- */

function Scaled({ layout, scale }: { layout: PageLayout; scale: number }) {
  const zoom = scale / POINT;
  return (
    // Without the clipping, one could scroll as far as if the page had its full size.
    <div className="size-full overflow-hidden">
      <div
        className="origin-top-left"
        style={{ transform: `scale(${zoom})`, "--zoom": zoom } as React.CSSProperties}
      >
        <PageView layout={layout} />
      </div>
    </div>
  );
}

/** The picture of a page. It is loaded again when the service was away for a moment. */
function SourcePicture({ alt, ...props }: { src: string; alt: string; className: string }) {
  const [attempt, setAttempt] = useState(0);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!failed) return;
    const timer = setTimeout(() => {
      setFailed(false);
      setAttempt((count) => count + 1);
    }, 3000);
    return () => clearTimeout(timer);
  }, [failed]);
  return (
    // eslint-disable-next-line @next/next/no-img-element -- private, and already the right size
    <img key={attempt} {...props} alt={alt} draggable={false} onError={() => setFailed(true)} />
  );
}

function StatusLine({
  document,
  layout,
  offline,
}: {
  document: DocumentDetail | null;
  layout: PageLayout | null;
  offline: boolean;
}) {
  const busy = document !== null && isBusy(document);
  const now = useNow(busy);
  if (!document) return <p className="mt-1 h-[1.4em] text-small text-dim">One moment</p>;
  if (offline) {
    return (
      <p className="mt-1 truncate text-small text-stop-soft">
        The OCR service does not answer. Trying again.
      </p>
    );
  }
  const since = Date.parse(document.started_at ?? document.created_at);
  const seconds = Math.max(0, Math.round((now - since) / 1000));
  const type = layout?.document_type?.replace(/_/g, " ");
  const facts = [
    busy && document.started_at && `${seconds} s`,
    pagesOf(document),
    type && type.charAt(0).toUpperCase() + type.slice(1),
  ].filter(Boolean);
  return (
    <p className="mt-1 flex min-w-0 items-center gap-2 text-small text-dim">
      <span role="status">
        <StatusText document={document} />
      </span>
      <span className="truncate tabular-nums">{facts.map((fact) => `· ${fact}`).join(" ")}</span>
    </p>
  );
}

function Pane({
  label,
  hidden,
  header,
  bodyRef,
  onScroll,
  onLead,
  children,
}: {
  label: string;
  /** Only on phones. */
  hidden: boolean;
  header: React.ReactNode;
  bodyRef: (node: HTMLDivElement) => () => void;
  onScroll: (event: UIEvent<HTMLDivElement>) => void;
  onLead: (node: HTMLElement) => void;
  children: React.ReactNode;
}) {
  return (
    <section
      aria-label={label}
      className={cx(
        "flex min-h-0 min-w-0 flex-col overflow-hidden rounded-xl bg-panel inset-ring inset-ring-line",
        hidden && "max-md:hidden",
      )}
    >
      <div className="flex h-12 shrink-0 items-center gap-2 border-b border-line pr-2 pl-4">
        {header}
      </div>
      <div
        ref={bodyRef}
        onScroll={onScroll}
        onPointerEnter={(event) => onLead(event.currentTarget)}
        onTouchStart={(event) => onLead(event.currentTarget)}
        onFocus={(event) => onLead(event.currentTarget)}
        tabIndex={0}
        className="flex min-h-0 flex-1 [scrollbar-width:thin] [scrollbar-color:var(--color-edge)_transparent] [scrollbar-gutter:stable] flex-col overflow-auto p-3 focus-visible:-outline-offset-2 sm:p-4"
      >
        {children}
      </div>
    </section>
  );
}

/** Below both sides, so that they stay equally high and scroll together to the end. */
function Notes({ notes, onAgain }: { notes: string[]; onAgain?: () => void }) {
  return (
    <div className="flex shrink-0 items-center gap-4 rounded-xl bg-panel py-2.5 pr-2.5 pl-4 text-small text-soft inset-ring inset-ring-line">
      <TriangleAlert aria-hidden className="size-4.5 shrink-0 text-dim" />
      <ul className="max-h-[4.5em] min-w-0 flex-1 overflow-auto">
        {notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
      {onAgain && <ToolButton onClick={onAgain}>Try again</ToolButton>}
    </div>
  );
}

function Switch<Value extends string>({
  label,
  value,
  onChange,
  options,
  className,
}: {
  label: string;
  value: Value;
  onChange: (value: Value) => void;
  options: [value: Value, label: string, count?: number][];
  className?: string;
}) {
  return (
    <div role="group" aria-label={label} className={cx("flex gap-1", className)}>
      {options.map(([option, name, count]) => (
        <button
          key={option}
          type="button"
          aria-pressed={option === value}
          onClick={() => onChange(option)}
          className="flex h-8.5 items-center gap-1.75 rounded-sm px-3 text-small font-medium text-dim transition-colors first:-ml-2 hover:text-bright aria-pressed:bg-raised aria-pressed:text-ink max-md:first:ml-0"
        >
          {name}
          {count !== undefined && count > 0 && (
            <span className="font-mono text-micro text-dim tabular-nums">{count}</span>
          )}
        </button>
      ))}
    </div>
  );
}

/** What the right side says before there is a result, or when there will be none. */
function Waiting({
  document,
  page,
  problem,
  reading,
  loading,
  onRetry,
  onAgain,
}: {
  document: DocumentDetail | null;
  page: PageSummary | undefined;
  problem: string | undefined;
  reading: boolean;
  /** The result exists and is on its way. */
  loading: boolean;
  /** Set when only the way to the result failed. */
  onRetry: (() => void) | undefined;
  /** Reads this page and the others that failed again, which costs money. */
  onAgain: () => void;
}) {
  if (loading) return null;
  if (!reading) {
    return (
      <Message
        title={`This ${page ? "page" : "document"} could not be read`}
        action={
          <ToolButton onClick={onRetry ?? onAgain}>
            <RotateCcw aria-hidden className="size-4" /> Try again
          </ToolButton>
        }
      >
        {problem ?? "There is no result for this page."}
      </Message>
    );
  }
  if (!page) {
    return (
      <Message
        title={document?.status === "queued" ? "Waiting for its turn" : "Opening the document"}
      >
        The pages appear here one by one.
      </Message>
    );
  }
  return (
    <Message title="Reading the page">
      A scan or photo takes about a minute. The AI reads it, compares every line with the picture,
      and looks for the fields.
    </Message>
  );
}

const showTab = (tab: Element | null) =>
  tab?.scrollIntoView({ block: "nearest", inline: "nearest" });

/** The open sheet stays in view, also when the row of sheets becomes narrower. */
function keepTabInView(row: HTMLDivElement) {
  const observer = new ResizeObserver(() => showTab(row.querySelector("[aria-pressed=true]")));
  observer.observe(row);
  return () => observer.disconnect();
}

function Pager({
  document,
  page,
  onPage,
}: {
  document: DocumentDetail | null;
  page: PageSummary | undefined;
  onPage: (page: number) => void;
}) {
  const pages = document?.pages ?? [];
  const index = page ? pages.indexOf(page) : -1;
  if (!document || !page || (pages.length < 2 && !page.name)) return <span />;
  if (pages.some(({ name }) => name)) {
    return (
      <div
        ref={keepTabInView}
        role="group"
        aria-label="Sheets"
        className="-m-1 flex min-w-0 [scrollbar-width:thin] [scrollbar-color:var(--color-edge)_transparent] gap-1 overflow-x-auto p-1"
        onWheel={(event) => {
          event.currentTarget.scrollLeft += event.deltaY; // a normal wheel only turns up and down
        }}
      >
        {pages.map((item) => (
          <button
            key={item.page_number}
            ref={item === page ? showTab : undefined}
            type="button"
            aria-pressed={item === page}
            onClick={() => onPage(item.page_number)}
            className="h-9 max-w-52 shrink-0 truncate rounded-sm px-3.5 text-small text-dim transition-colors hover:text-bright aria-pressed:bg-raised aria-pressed:text-ink"
          >
            {item.name ?? `Page ${item.page_number}`}
          </button>
        ))}
      </div>
    );
  }
  return (
    <div role="group" aria-label="Pages" className="flex items-center gap-1">
      <ToolButton
        look="bare"
        aria-label="Page before"
        className="w-9"
        disabled={index <= 0}
        onClick={() => onPage(pages[index - 1]!.page_number)}
      >
        <ChevronLeft aria-hidden className="size-5" />
      </ToolButton>
      <span className="text-soft tabular-nums">
        Page {page.page_number} of {document.page_count ?? pages.length}
      </span>
      <ToolButton
        look="bare"
        aria-label="Next page"
        className="w-9"
        disabled={index >= pages.length - 1}
        onClick={() => onPage(pages[index + 1]!.page_number)}
      >
        <ChevronRight aria-hidden className="size-5" />
      </ToolButton>
    </div>
  );
}

function Zoom({
  value,
  percent,
  onChange,
}: {
  value: number;
  percent: number;
  onChange: (zoom: number) => void;
}) {
  const smaller = zooms.findLast((step) => step < value);
  const larger = zooms.find((step) => step > value);
  return (
    <div role="group" aria-label="Zoom" className="flex shrink-0 items-center gap-1">
      <ToolButton
        look="bare"
        aria-label="Smaller"
        className="w-9"
        disabled={smaller === undefined}
        onClick={() => smaller && onChange(smaller)}
      >
        <Minus aria-hidden className="size-4.5" />
      </ToolButton>
      <ToolButton
        look="bare"
        title="Fit to the width"
        aria-label={`${percent}%, fit to the width`}
        className="min-w-14 tabular-nums"
        onClick={() => onChange(1)}
      >
        {percent}%
      </ToolButton>
      <ToolButton
        look="bare"
        aria-label="Larger"
        className="w-9"
        disabled={larger === undefined}
        onClick={() => larger && onChange(larger)}
      >
        <Plus aria-hidden className="size-4.5" />
      </ToolButton>
    </div>
  );
}

const menuItem =
  "flex w-full items-center rounded-md px-3 py-2.5 text-left text-small text-soft transition-colors hover:bg-hover hover:text-bright";

function Menus({
  document,
  onAgain,
  onDelete,
}: {
  document: DocumentDetail | null;
  onAgain: (mode: "auto" | "vision") => void;
  onDelete: () => void;
}) {
  if (!document) return null;
  const { id, filename } = document;
  const ready = document.pages.some((page) => page.has_layout);
  const busy = isBusy(document);
  // Pictures are read by the AI anyway, and spreadsheets have no picture to read.
  const hasOwnText = !["image", "spreadsheet", "text"].includes(document.kind);

  return (
    <div className="flex items-center sm:gap-1">
      <Popover label="Download" trigger={<Download aria-hidden className="size-5" />}>
        {(close) => (
          <div onClick={close}>
            {ready && (
              <>
                <a
                  className={menuItem}
                  href={exportUrl(id, "html")}
                  target="_blank"
                  rel="noreferrer"
                >
                  Open the result as a page, to print it
                </a>
                <a className={menuItem} href={exportUrl(id, "html")} download={`${filename}.html`}>
                  Download the result (HTML)
                </a>
                <a className={menuItem} href={exportUrl(id, "text")} download={`${filename}.txt`}>
                  Download the text (TXT)
                </a>
              </>
            )}
            <a className={menuItem} href={exportUrl(id, "file")} download={filename}>
              Download your document
            </a>
          </div>
        )}
      </Popover>
      <Popover label="More" trigger={<EllipsisVertical aria-hidden className="size-5" />}>
        {(close) => (
          <MoreMenu
            busy={busy}
            hasOwnText={hasOwnText}
            onAgain={(mode) => {
              close();
              onAgain(mode);
            }}
            onDelete={() => {
              close();
              onDelete();
            }}
          />
        )}
      </Popover>
    </div>
  );
}

function MoreMenu({
  busy,
  hasOwnText,
  onAgain,
  onDelete,
}: {
  busy: boolean;
  hasOwnText: boolean;
  onAgain: (mode: "auto" | "vision") => void;
  onDelete: () => void;
}) {
  const [asking, setAsking] = useState(false);
  return (
    <>
      <button
        type="button"
        className={cx(menuItem, "disabled:opacity-40")}
        disabled={busy}
        onClick={() => onAgain("auto")}
      >
        Read it again
      </button>
      {hasOwnText && (
        <button
          type="button"
          className={cx(menuItem, "disabled:opacity-40")}
          disabled={busy}
          onClick={() => onAgain("vision")}
        >
          Read it from the picture instead, when copied text is wrong
        </button>
      )}
      {asking ? (
        // "Keep it" comes first, so that the second click of a double click deletes nothing.
        <div role="group" aria-label="Really delete the document?" className="flex gap-1.5 p-1">
          <ToolButton autoFocus onClick={() => setAsking(false)}>
            Keep it
          </ToolButton>
          <ToolButton className="text-stop-soft" onClick={onDelete}>
            Delete it for good
          </ToolButton>
        </div>
      ) : (
        <button
          type="button"
          className={cx(menuItem, "text-stop-soft hover:text-stop-soft")}
          onClick={() => setAsking(true)}
        >
          Delete the document
        </button>
      )}
    </>
  );
}
