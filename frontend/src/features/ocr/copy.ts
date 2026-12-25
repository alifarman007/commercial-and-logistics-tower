import { labelOf, rowsOf } from "./targets";
import type { DocumentField, Table, TableCell } from "./types";

export type Copy = { text: string; html?: string };

/** Puts text on the clipboard. Programs like Excel and Word take the HTML when there is some. */
export async function copy({ text, html }: Copy) {
  // Chrome cleans the HTML it gets through `navigator.clipboard`, and Excel would no longer be told
  // which cells are text. A copy event passes it on as it is.
  if (html && copyByEvent({ text, html })) return true;
  try {
    if (html) {
      const blob = (type: string, content: string) => new Blob([content], { type });
      await navigator.clipboard.write([
        new ClipboardItem({
          "text/plain": blob("text/plain", text),
          "text/html": blob("text/html", html),
        }),
      ]);
    } else {
      await navigator.clipboard.writeText(text);
    }
    return true;
  } catch {
    return copyByEvent({ text, html });
  }
}

/** Also works without https, where browsers have no `navigator.clipboard`. */
function copyByEvent({ text, html }: Copy) {
  let filled = false;
  const fill = (event: ClipboardEvent) => {
    if (!event.clipboardData) return;
    event.preventDefault();
    event.clipboardData.setData("text/plain", text);
    if (html) event.clipboardData.setData("text/html", html);
    filled = true;
  };
  document.addEventListener("copy", fill);
  const done = document.execCommand("copy");
  document.removeEventListener("copy", fill);
  return done && filled;
}

const escapeHtml = (text: string) =>
  text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/\n/g, `<br style="mso-data-placement:same-cell">`); // Excel would begin a new row

const inSheet = (text: string) => (/[\t\n"]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text);

const currency = String.raw`(?:US\$|[$€£¥₹৳]|USD|EUR|GBP|BDT|INR|CNY|JPY|AED|Tk\.?|Rs\.?)`;
// 12, 6109.10, 1,250.00, 1,25,000.00, USD 1,250.00, 12.5% and (1,250.00), which is negative.
const amount = new RegExp(
  String.raw`^(\()?([-−])?(${currency}\s?)?` +
    String.raw`(0|[1-9]\d{0,10}|[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d?(?:,\d{2})+,\d{3})(\.\d+)?` +
    String.raw`(%|\s?${currency})?(\))?$`,
);

/**
 * Tells Excel what is in a cell. By itself it turns "0041" into 41, "12-1" into a date and 6109.10
 * into 6109.1, and it takes 1,25,000.00 for a text that no sum contains. So amounts are given as a
 * number together with the way they are printed, and everything else is a text.
 */
function forExcel(text: string) {
  const [, open, minus, before = "", whole = "", decimals = "", after = "", close] =
    amount.exec(text.trim()) ?? [];
  const digits = whole.replace(/,/g, "") + decimals;
  if (!whole || !open !== !close || digits.length > 16) return numberFormat("@");

  const literal = (part: string) => part.replace(/[^%]/g, "\\$&");
  const printed = (number: string) =>
    literal(before) + number + decimals.replace(/\d/g, "0") + literal(after);
  const commas = whole.split(",").length - 1;
  const below = Boolean(open || minus);
  const negative = (format: string) => (open ? `\\(${format}\\)` : `\\-${format}`);
  const plain = printed(commas ? "#,##0" : "0");
  let format = plain;
  if (/,\d\d,/.test(whole)) {
    const lakhs = (groups: number) => printed("##\\,".repeat(groups) + "##0");
    const from = (groups: number) => `1${"0".repeat(2 * groups + 1)}`; // the smallest with so many
    const most = Math.max(commas, 3);
    format = below
      ? `[<=-${from(commas)}]${negative(lakhs(commas))};[<0]${negative(plain)};${plain}`
      : `[>=${from(most)}]${lakhs(most)};[>=${from(most - 1)}]${lakhs(most - 1)};${plain}`;
  } else if (open) {
    format = `${plain};${negative(plain)}`;
  }
  const value = Number(digits) * (below ? -1 : 1) * (after === "%" ? 0.01 : 1);
  return ` x:num="${Number(value.toPrecision(15))}"${format === "0" ? "" : numberFormat(format)}`;
}

const numberFormat = (format: string) =>
  ` style="mso-number-format:'${format.replace(/[^\w]/g, "\\$&")}'"`;

/** Excel only reads `x:num` when the name space stands at the top. */
const sheet = (rows: string[]) =>
  `<html xmlns:x="urn:schemas-microsoft-com:office:excel"><meta charset="utf-8">` +
  `<table border="1" style="border-collapse:collapse">${rows.join("")}</table></html>`;

/** A table that lands in the cells of Excel. */
export function tableCopy(table: Table): Copy {
  const rows = rowsOf(table);
  const inText = (cells: TableCell[]) => {
    const line = Array.from({ length: table.column_count }, () => "");
    for (const { column, text } of cells) line[column] = inSheet(text);
    return line.join("\t");
  };
  const inHtml = ({ header, row_span, column_span, text }: TableCell) => {
    const tag = header ? "th" : "td";
    const spans =
      (row_span > 1 ? ` rowspan="${row_span}"` : "") +
      (column_span > 1 ? ` colspan="${column_span}"` : "");
    return `<${tag}${spans}${text && forExcel(text)}>${escapeHtml(text)}</${tag}>`;
  };
  return {
    text: rows.map(inText).join("\n"),
    html: sheet(rows.map((cells) => `<tr>${cells.map(inHtml).join("")}</tr>`)),
  };
}

/** Two columns: the name of every field and its value. */
export function fieldsCopy(fields: DocumentField[]): Copy {
  const rows = fields.map((field) => [labelOf(field), field.value] as const);
  return {
    text: rows.map((row) => row.map(inSheet).join("\t")).join("\n"),
    html: sheet(
      rows.map(
        ([label, value]) =>
          `<tr><td${numberFormat("@")}>${escapeHtml(label)}</td><td${forExcel(value)}>${escapeHtml(value)}</td></tr>`,
      ),
    ),
  };
}
