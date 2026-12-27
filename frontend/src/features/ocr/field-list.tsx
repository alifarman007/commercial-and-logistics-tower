import { CheckIcon as Check, CopyIcon, TableIcon as Table2 } from "@phosphor-icons/react";
import { useState } from "react";
import { cx } from "@/lib/cx";
import { fieldsCopy, tableCopy, type Copy } from "./copy";
import { Message, ToolButton } from "./parts";
import { cellId, isDoubtful, labelOf, rowsOf, type Target } from "./targets";
import type { PageLayout, Table } from "./types";

/** All fields and tables of a page as a list. Pointing at one shows it on the page. */
export function FieldList({
  layout,
  targets,
  pending,
  onPoint,
  onCopy,
}: {
  layout: PageLayout;
  targets: Target[];
  /** The AI is still looking for fields. */
  pending: boolean;
  onPoint: (target: Target | null) => void;
  onCopy: (copy: Copy, name: string) => Promise<boolean>;
}) {
  const { fields, tables } = layout;
  const places = new Map(
    targets.filter(({ kind }) => kind === "field").map((target) => [target.id, target]),
  );
  if (!fields.length && !tables.length) {
    return (
      <Message title={pending ? "Looking for fields" : "No fields on this page"}>
        {pending
          ? "The text is ready. The names and values follow in a moment."
          : "The page has no pairs of a name and a value, and no tables. Its text is under Document."}
      </Message>
    );
  }

  const doubtful = new Set(
    targets.filter((target) => target.kind === "cell" && target.doubtful).map(({ id }) => id),
  );

  return (
    <div className="mx-auto w-full max-w-3xl pb-4">
      {fields.length > 0 && (
        <section>
          <ListHeader
            title="Fields"
            count={fields.length}
            onCopy={() => onCopy(fieldsCopy(fields), "All fields")}
          />
          <ul className="border-b border-line">
            {fields.map((field) => {
              const label = labelOf(field);
              return (
                <li key={field.id} className="border-t border-line">
                  <CopyRow
                    label={label}
                    value={field.value}
                    doubtful={isDoubtful(field.confidence)}
                    onPoint={(on) => onPoint((on && places.get(field.id)) || null)}
                    onCopy={() => onCopy({ text: field.value }, label)}
                  />
                </li>
              );
            })}
          </ul>
        </section>
      )}
      {tables.map((table, index) => (
        <section key={table.id} className="mt-9">
          <ListHeader
            title={table.title || (tables.length > 1 ? `Table ${index + 1}` : "Table")}
            onCopy={() => onCopy(tableCopy(table), "Table")}
            hint="Paste it into Excel"
          />
          <TableView table={table} doubtful={doubtful} />
        </section>
      ))}
    </div>
  );
}

function useDone() {
  const [done, setDone] = useState(false);
  return [
    done,
    (copied: Promise<boolean>) =>
      void copied.then((worked) => {
        if (!worked) return;
        setDone(true);
        setTimeout(() => setDone(false), 1400);
      }),
  ] as const;
}

function ListHeader({
  title,
  count,
  hint,
  onCopy,
}: {
  title: string;
  count?: number;
  hint?: string;
  onCopy: () => Promise<boolean>;
}) {
  const [done, run] = useDone();
  return (
    <header className="flex items-center gap-3 pb-3">
      <h3 className="truncate heading text-[1.125rem]">{title}</h3>
      {count !== undefined && <span className="text-small text-dim tabular-nums">{count}</span>}
      <ToolButton className="ml-auto" title={hint} onClick={() => run(onCopy())}>
        {done ? (
          <Check aria-hidden className="size-4 text-ok" />
        ) : hint ? (
          <Table2 aria-hidden className="size-4" />
        ) : (
          <CopyIcon aria-hidden className="size-4" />
        )}
        {done ? "Copied" : hint ? "Copy table" : "Copy all"}
      </ToolButton>
    </header>
  );
}

function CopyRow({
  label,
  value,
  doubtful,
  onPoint,
  onCopy,
}: {
  label: string;
  value: string;
  doubtful: boolean;
  onPoint: (on: boolean) => void;
  onCopy: () => Promise<boolean>;
}) {
  const [done, run] = useDone();
  return (
    <button
      type="button"
      onClick={() => run(onCopy())}
      onPointerEnter={() => onPoint(true)}
      onPointerLeave={() => onPoint(false)}
      onFocus={() => onPoint(true)}
      onBlur={() => onPoint(false)}
      className="group relative grid w-full grid-cols-[minmax(0,1fr)_auto] items-start gap-x-4 gap-y-0.5 rounded-md px-2.5 py-2.75 text-left transition-colors hover:bg-hover focus-visible:-outline-offset-2 sm:grid-cols-[minmax(0,11rem)_minmax(0,1fr)_auto]"
    >
      <span className="pt-0.5 text-small text-dim max-sm:col-span-2">{label}</span>
      <span className="min-w-0 font-[550] break-words whitespace-pre-line text-ink">
        {value}
        {doubtful && (
          <span className="mt-0.5 block text-small font-normal text-stop-soft">
            Not sure, please compare
          </span>
        )}
      </span>
      <span
        className={cx(
          "flex h-6 items-center gap-1.5 text-micro transition-colors",
          done ? "text-ok" : "text-dim group-hover:text-cyan",
        )}
      >
        {done && "Copied"}
        {done ? (
          <Check aria-hidden className="size-4.5" />
        ) : (
          <CopyIcon aria-hidden className="size-4.5" />
        )}
        <span className="sr-only">Copy</span>
      </span>
    </button>
  );
}

function TableView({ table, doubtful }: { table: Table; doubtful: Set<string> }) {
  return (
    <div className="[scrollbar-width:thin] overflow-x-auto rounded-lg inset-ring inset-ring-line">
      <table className="w-full border-collapse text-small">
        <tbody>
          {rowsOf(table).map((cells, row) => (
            <tr key={row}>
              {cells.map((cell) => {
                const Cell = cell.header ? "th" : "td";
                const unsure = doubtful.has(cellId(table, cell));
                return (
                  <Cell
                    key={cell.column}
                    title={unsure ? "Not sure, please compare" : undefined}
                    rowSpan={cell.row_span > 1 ? cell.row_span : undefined}
                    colSpan={cell.column_span > 1 ? cell.column_span : undefined}
                    className={cx(
                      "border border-line px-2.5 py-1.75 text-left align-top",
                      cell.header ? "bg-raised font-[620] text-ink" : "text-soft",
                      /^[-(]?[\d.,\s$€£%]+\)?$/.test(cell.text) && "text-right tabular-nums",
                      /^\S{1,20}$/.test(cell.text) ? "whitespace-nowrap" : "whitespace-pre-line",
                      unsure && "outline-[1.5px] -outline-offset-3 outline-stop outline-dashed",
                    )}
                  >
                    {cell.text}
                  </Cell>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
