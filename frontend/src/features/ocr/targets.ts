import { around, contains, extentOf } from "./geometry";
import type { Box, DocumentField, PageLayout, Table, TableCell } from "./types";

/** Something on the page that one click copies. */
export type Target = {
  id: string;
  kind: "field" | "cell" | "text";
  box: Box;
  text: string;
  label: string | null;
  /** The AI was not sure, so a person should compare it with the source. */
  doubtful: boolean;
  /** Marked all the time, not only while the pointer is on it. */
  marked: boolean;
};

const SURE = 0.7;

export const isDoubtful = (confidence: number | null) => confidence !== null && confidence < SURE;

export const cellId = (table: Table, { row, column }: { row: number; column: number }) =>
  `${table.id}-${row}-${column}`;

const blank = { row_span: 1, column_span: 1, text: "", header: false, bbox: null, element_ids: [] };

/** The rows of a table without gaps. The service leaves out cells in which nothing is printed. */
export function rowsOf({ row_count, column_count, cells }: Table): TableCell[][] {
  const rows = Array.from({ length: row_count }, () => ({
    cells: [] as TableCell[],
    taken: new Set<number>(),
  }));
  for (const cell of cells) {
    rows[cell.row]?.cells.push(cell);
    for (const { taken } of rows.slice(cell.row, cell.row + cell.row_span)) {
      for (let column = 0; column < cell.column_span; column++) taken.add(cell.column + column);
    }
  }
  return rows.map(({ cells: line, taken }, row) => {
    for (let column = 0; column < column_count; column++) {
      if (!taken.has(column)) line.push({ ...blank, row, column });
    }
    return line.sort((a, b) => a.column - b.column);
  });
}

/** The label as it is printed, or the name of the field: `invoice_number` is "Invoice number". */
export function labelOf({ label, key }: DocumentField) {
  const printed = label?.replace(/\s+/g, " ").replace(/[\s:]+$/, "");
  if (printed) return printed;
  const words = key.replace(/_/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/**
 * Fields first, then table cells, then every other text. Small ones come before large ones. Fields are
 * marked, and everything the AI was not sure about.
 */
export function targetsOf(layout: PageLayout): Target[] {
  const elements = new Map(layout.elements.map((element) => [element.id, element]));
  const unsure = (id: string) => {
    const element = elements.get(id);
    return element?.type === "text" && isDoubtful(element.confidence);
  };
  const inField = new Set(layout.fields.flatMap((field) => field.value_element_ids));
  const inCell = new Set(
    layout.tables.flatMap(({ cells }) => cells.flatMap((cell) => cell.element_ids)),
  );
  const boxOf = (ids: string[]) =>
    around(ids.flatMap((id) => elements.get(id) ?? []).map((element) => extentOf(element)));

  const fields = layout.fields.flatMap((field): Target[] => {
    const box = boxOf(field.value_element_ids) ?? field.bbox;
    if (!box || !field.value.trim()) return [];
    return [
      {
        id: field.id,
        kind: "field",
        box,
        text: field.value,
        label: labelOf(field),
        doubtful: isDoubtful(field.confidence),
        marked: true,
      },
    ];
  });

  const cells = layout.tables.flatMap((table) =>
    table.cells.flatMap((cell): Target[] => {
      const box = cell.bbox ?? boxOf(cell.element_ids);
      if (!box || !cell.text.trim()) return [];
      const doubtful = cell.element_ids.some(unsure);
      const marked = doubtful && !cell.element_ids.some((id) => inField.has(id));
      return [
        {
          id: cellId(table, cell),
          kind: "cell",
          box,
          text: cell.text,
          label: null,
          doubtful,
          marked,
        },
      ];
    }),
  );

  const texts = layout.elements.flatMap((element): Target[] => {
    if (element.type !== "text" && element.type !== "image") return [];
    if (!element.text?.trim()) return [];
    const { id, text } = element;
    const doubtful = unsure(id);
    const marked = doubtful && !inField.has(id) && !inCell.has(id);
    return [{ id, kind: "text", box: extentOf(element), text, label: null, doubtful, marked }];
  });

  const bySize = (one: Target, other: Target) =>
    one.box.width * one.box.height - other.box.width * other.box.height;
  return [...fields.sort(bySize), ...cells.sort(bySize), ...texts.sort(bySize)];
}

export const targetAt = (targets: Target[], x: number, y: number) =>
  targets.find(({ box }) => contains(box, x, y, 1)) ?? null;
