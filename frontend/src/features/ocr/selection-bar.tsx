import {
  CheckIcon as Check,
  CircleNotchIcon as LoaderCircle,
  CopyIcon,
  PaperPlaneTiltIcon as Send,
  XIcon as X,
} from "@phosphor-icons/react";
import { cx } from "@/lib/cx";
import { plural, ToolButton, useDone } from "./parts";
import type { Selection } from "./use-selection";

/** What can be done with the ticked fields. Below both sides, so that they stay equally high. */
export function SelectionBar({
  selection: { selected, delivery, clear, send },
  page,
  onCopy,
}: {
  selection: Selection;
  /** The open page. */
  page: number | undefined;
  onCopy: () => Promise<boolean>;
}) {
  const [copied, run] = useDone();
  const count = selected.length;
  const sending = delivery?.state === "sending";
  const failed = delivery?.state === "failed";
  // Until somebody changes a tick. When a page is read again, the ticks that stay were sent as well.
  const sent = delivery?.state === "sent";

  const elsewhere = selected.filter((item) => item.page !== page).length;

  return (
    <div
      role="group"
      aria-label="Selected fields"
      className={cx(
        "grid shrink-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 rounded-xl bg-panel py-2.5 pr-2.5 pl-4 text-small text-soft inset-ring inset-ring-line",
        !count && !failed && !sending && "max-md:hidden", // phones need the room, and the boxes say enough
      )}
    >
      <p role="status" className={cx("tabular-nums", sent && "flex items-center gap-1.75 text-ok")}>
        {sending ? (
          `Sending ${plural(delivery.fields.length, "field")}`
        ) : sent ? (
          <>
            <Check aria-hidden className="size-4 shrink-0" />
            {plural(delivery.fields.length, "field")} sent at {delivery.note}
          </>
        ) : count ? (
          <>
            <b className="font-[620] text-ink">{plural(count, "field")} selected</b>
            {elsewhere > 0 && (
              <span className="max-sm:block max-sm:text-micro">
                <span className="max-sm:hidden">, </span>
                {elsewhere < count && `${elsewhere} `}not on this page
              </span>
            )}
          </>
        ) : (
          "Select fields to copy or send them together."
        )}
      </p>
      <div className={cx("flex items-center gap-2", failed && "sm:row-span-2")}>
        {(count > 0 || failed) && (
          <ToolButton
            look="bare"
            aria-label="Clear the selection"
            title="Clear the selection"
            className="w-9 max-sm:-mr-1"
            disabled={sending}
            onClick={clear}
          >
            <X aria-hidden className="size-4.5" />
          </ToolButton>
        )}
        <ToolButton
          title="Copy the names and values of the selected fields"
          className="max-sm:w-10 sm:min-w-25"
          disabled={!count}
          onClick={() => run(onCopy())}
        >
          {copied ? (
            <Check aria-hidden className="size-4 text-ok" />
          ) : (
            <CopyIcon aria-hidden className="size-4" />
          )}
          <span className="max-sm:hidden">{copied ? "Copied" : "Copy"}</span>
        </ToolButton>
        <ToolButton
          look="main"
          title="Send the selected fields as JSON to the connected system"
          className="max-sm:px-3 sm:min-w-28"
          disabled={!count || sending || sent}
          onClick={() => void send()}
        >
          {sending ? (
            <LoaderCircle aria-hidden className="size-4 animate-spin" />
          ) : sent ? (
            <Check aria-hidden className="size-4" />
          ) : (
            <Send aria-hidden className="size-4" />
          )}
          {sending ? "Sending" : sent && count ? "Sent" : "Send"}
        </ToolButton>
      </div>
      {failed && (
        <p role="alert" className="text-pretty text-stop-soft max-sm:col-span-2 max-sm:pt-1.5">
          {delivery.note}
        </p>
      )}
    </div>
  );
}
