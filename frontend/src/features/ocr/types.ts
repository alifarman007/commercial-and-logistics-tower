// What the OCR service answers. The same names as in backend/app/schemas.

export type ServiceError = { code: string; message: string };

export type DocumentStatus = "queued" | "processing" | "completed" | "partial" | "failed";

export type DocumentSummary = {
  id: string;
  filename: string;
  kind: "pdf" | "image" | "spreadsheet" | "word" | "presentation" | "text";
  size_bytes: number;
  ocr_mode: "auto" | "vision";
  status: DocumentStatus;
  /** null until the file has been opened */
  page_count: number | null;
  pages_done: number;
  error: ServiceError | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};

export type PageSummary = {
  page_number: number;
  /** Sheet name of a spreadsheet. */
  name: string | null;
  status: "pending" | "completed" | "failed";
  has_layout: boolean;
  source: "native" | "vision";
  width: number;
  height: number;
  /** Picture of the source page. Spreadsheets and text files have none. */
  image_url: string | null;
  error: ServiceError | null;
};

export type DocumentDetail = DocumentSummary & { pages: PageSummary[] };

export type UploadRules = {
  max_upload_mb: number;
  max_pages: number;
  file_types: { extension: string; label: string }[];
};

export type Health = {
  status: "ok" | "unavailable";
  worker: "running" | "stopped" | "disabled";
  azure_configured: boolean;
};

/** One unit is 1/72 inch. The origin is the top left corner of the page. */
export type Box = { x: number; y: number; width: number; height: number };

type StrokeStyle = "solid" | "dashed" | "dotted" | "double";

export type TextElement = {
  type: "text";
  id: string;
  /** The box before it is turned by `rotation` degrees around its centre. */
  bbox: Box;
  rotation: number;
  text: string;
  /** `stretch`: one line of exactly this width. `box`: text inside a cell. */
  fit: "stretch" | "box";
  baseline: number | null;
  wrap: boolean;
  clip: boolean;
  confidence: number | null;
  style: {
    font_family: string | null;
    font_category: "sans-serif" | "serif" | "monospace" | "cursive";
    font_size: number;
    bold: boolean;
    italic: boolean;
    underline: boolean;
    strikethrough: boolean;
    letter_spacing: number;
    word_spacing: number;
    color: string;
    opacity: number;
    background: string | null;
    align: "left" | "center" | "right" | "justify";
    vertical_align: "top" | "middle" | "bottom";
  };
};

export type LineElement = {
  type: "line";
  id: string;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  color: string;
  width: number;
  style: StrokeStyle;
  dash: number[] | null;
  opacity: number;
};

type Shape = {
  id: string;
  bbox: Box;
  fill: string | null;
  stroke: string | null;
  stroke_width: number;
  stroke_style: StrokeStyle;
  dash: number[] | null;
  opacity: number;
};

export type RectElement = Shape & { type: "rect"; radius: number };
export type PathElement = Shape & { type: "path"; d: string; fill_rule: "nonzero" | "evenodd" };

export type ImageElement = {
  type: "image";
  id: string;
  bbox: Box;
  rotation: number;
  url: string | null;
  /** Words inside a logo or stamp. */
  text: string | null;
  description: string | null;
  opacity: number;
};

export type PageElement = TextElement | LineElement | RectElement | PathElement | ImageElement;

export type TableCell = {
  row: number;
  column: number;
  row_span: number;
  column_span: number;
  text: string;
  header: boolean;
  bbox: Box | null;
  element_ids: string[];
};

export type Table = {
  id: string;
  bbox: Box;
  title: string | null;
  row_count: number;
  column_count: number;
  cells: TableCell[];
};

export type DocumentField = {
  id: string;
  key: string;
  label: string | null;
  value: string;
  /** Where the value is on the page. */
  bbox: Box | null;
  value_element_ids: string[];
  confidence: number | null;
};

export type PageLayout = {
  page_number: number;
  name: string | null;
  width: number;
  height: number;
  background: string;
  source: "native" | "vision";
  document_type: string | null;
  /** Draw them from first to last. */
  elements: PageElement[];
  tables: Table[];
  fields: DocumentField[];
  text: string;
  warnings: string[];
};
