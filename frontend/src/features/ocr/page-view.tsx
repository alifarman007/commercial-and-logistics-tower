import { memo, type CSSProperties, type ReactNode } from "react";
import { cx } from "@/lib/cx";
import { serviceUrl } from "./api";
import { extentOf } from "./geometry";
import css from "./page-view.module.css";
import type {
  Box,
  ImageElement,
  LineElement,
  PageLayout,
  PathElement,
  RectElement,
  TextElement,
} from "./types";

/** Draws a page so that it looks like the source. One unit of the page is 1pt, all text is real text. */
export const PageView = memo(function PageView({ layout }: { layout: PageLayout }) {
  const { width, height, background } = layout;
  return (
    <div
      className={css.page}
      style={{ width: `${width}pt`, height: `${height}pt`, background }}
      data-page={layout.page_number}
    >
      {stack(layout).map((layer, index) =>
        Array.isArray(layer) ? (
          <svg
            key={index}
            aria-hidden
            width={`${width}pt`}
            height={`${height}pt`}
            viewBox={`0 0 ${width} ${height}`}
          >
            {layer}
          </svg>
        ) : (
          layer
        ),
      )}
    </div>
  );
});

const BAND = 12;

/**
 * Drawings and texts in paint order. A shape joins the last drawing when it touches no text that came
 * after it, otherwise a table drawn cell by cell would need thousands of drawings.
 */
function stack(layout: PageLayout) {
  const layers: (ReactNode | ReactNode[])[] = [];
  let drawing: ReactNode[] | null = null;
  let texts = new Map<number, Box[]>(); // since the last drawing began, by height on the page

  const bands = (box: Box) => {
    const top = Math.max(box.y, 0);
    const bottom = Math.max(top, Math.min(box.y + box.height, layout.height));
    const first = Math.floor(top / BAND);
    return Array.from({ length: Math.floor(bottom / BAND) - first + 1 }, (_, n) => first + n);
  };
  const coversText = (box: Box) =>
    bands(box).some((band) => texts.get(band)?.some((text) => touches(box, text)));

  const addText = (node: ReactNode, box: Box) => {
    if (!node) return;
    layers.push(node);
    for (const band of bands(box)) texts.set(band, [...(texts.get(band) ?? []), box]);
  };
  const addShape = (node: ReactNode, box: Box) => {
    if (!drawing || coversText(box)) {
      drawing = [];
      layers.push(drawing);
      texts = new Map();
    }
    drawing.push(node);
  };

  for (const element of layout.elements) {
    const extent = extentOf(element);
    if (element.type === "text") {
      addText(element.fit === "box" ? cellText(element) : lineText(element), extent);
    } else if (element.type === "image") {
      if (!element.url) continue;
      addShape(picture(element), extent);
      addText(pictureText(element), extent);
    } else {
      addShape(shape(element), extent);
    }
  }
  return layers;
}

const MARGIN = 2; // letters reach a little beyond their box

const touches = (box: Box, text: Box) =>
  box.x < text.x + text.width + MARGIN &&
  text.x < box.x + box.width + MARGIN &&
  box.y < text.y + text.height + MARGIN &&
  text.y < box.y + box.height + MARGIN;

const place = (box: Box, degrees: number): CSSProperties => ({
  left: `${box.x}pt`,
  top: `${box.y}pt`,
  width: `${box.width}pt`,
  height: `${box.height}pt`,
  transform: degrees ? `rotate(${degrees}deg)` : undefined,
});

/* ---------- Text ---------- */

function lineText(element: TextElement) {
  const { bbox, style } = element;
  if (!element.text.trim()) return null;
  const light = isLight(style.color);
  const ink = light ? "#000000" : style.color;
  // Browsers add the letter spacing after the last letter too.
  const length = bbox.width + style.letter_spacing;
  const css_: CSSProperties & { "--ink"?: string } = {
    ...place(bbox, element.rotation),
    ...fontOf(element),
    color: ink,
    background: style.background ?? undefined,
  };
  if (light) css_["--ink"] = style.color;
  return (
    <div key={element.id} className={cx(css.line, light && css.light)} style={css_}>
      <Letters box={bbox}>
        <text
          y={element.baseline ?? bbox.height * 0.79}
          fontSize={style.font_size}
          fill={ink}
          letterSpacing={style.letter_spacing || undefined}
          wordSpacing={style.word_spacing || undefined}
          textLength={length > 0 && bbox.width > 0 ? length : undefined}
          lengthAdjust="spacingAndGlyphs"
          fillOpacity={style.opacity < 1 ? style.opacity : undefined}
          textDecoration={decoration(element)}
        >
          {oneLine(element.text)}
        </text>
      </Letters>
    </div>
  );
}

function Letters({ box, children }: { box: Box; children: ReactNode }) {
  const width = Math.max(box.width, 0.01);
  const height = Math.max(box.height, 0.01);
  return (
    <div>
      <svg width={`${width}pt`} height={`${height}pt`} viewBox={`0 0 ${width} ${height}`}>
        {children}
      </svg>
    </div>
  );
}

const inRow = { left: "flex-start", center: "center", right: "flex-end", justify: "flex-start" };
const inColumn = { top: "flex-start", middle: "center", bottom: "flex-end" };

function cellText(element: TextElement) {
  const { style } = element;
  return (
    <div
      key={element.id}
      className={cx(
        css.box,
        element.wrap ? css.wrap : css.nowrap,
        element.clip && css.clip,
        style.align === "justify" && css.justify,
      )}
      style={{
        ...place(element.bbox, element.rotation),
        ...fontOf(element),
        color: style.color,
        justifyContent: inRow[style.align],
        alignItems: inColumn[style.vertical_align],
        textAlign: style.align,
        background: style.background ?? undefined,
        textDecoration: decoration(element),
      }}
    >
      <span>{element.text}</span>
    </div>
  );
}

/** The words inside a logo or stamp, invisible on top of it, so they can be selected and copied. */
function pictureText(element: ImageElement) {
  const { bbox } = element;
  const lines = (element.text ?? "").split("\n").filter((line) => line.trim());
  if (!lines.length || bbox.width < 1 || bbox.height < 1) return null;
  const step = bbox.height / lines.length;
  const longest = Math.max(...lines.map((line) => line.length)) * 0.55;
  const size = Math.max(Math.min(step * 0.8, bbox.width / longest), 0.5);
  return (
    <div
      key={`${element.id}-text`}
      className={css.line}
      style={place(bbox, element.rotation)}
      aria-label={element.description ?? undefined}
    >
      {lines.map((line, index) => {
        const row = { x: 0, y: index * step, width: bbox.width, height: step };
        return (
          <div key={index} className={css.line} style={{ ...place(row, 0), fontSize: `${size}pt` }}>
            <Letters box={row}>
              <text y={step / 2 + size * 0.35} fontSize={size} fillOpacity="0">
                {oneLine(line)}
              </text>
            </Letters>
          </div>
        );
      })}
    </div>
  );
}

const oneLine = (text: string) => text.replace(/[\n\t]/g, " ");

const decoration = ({ style }: TextElement) =>
  [style.underline && "underline", style.strikethrough && "line-through"]
    .filter(Boolean)
    .join(" ") || undefined;

/** Too light to be read on white paper. */
function isLight(color: string) {
  const [red = 0, green = 0, blue = 0] = [1, 3, 5].map((at) =>
    parseInt(color.slice(at, at + 2), 16),
  );
  return 0.299 * red + 0.587 * green + 0.114 * blue > 190;
}

// Fonts with the same letter widths, for computers that do not have the original.
const twins: Record<string, string> = {
  arial: "'Liberation Sans', Arimo, Helvetica",
  helvetica: "Arial, 'Liberation Sans', Arimo",
  calibri: "Carlito",
  cambria: "Caladea",
  timesnewroman: "'Liberation Serif', Tinos, Times",
  times: "'Times New Roman', 'Liberation Serif', Tinos",
  couriernew: "'Liberation Mono', Cousine, Courier",
  courier: "'Courier New', 'Liberation Mono', Cousine",
};
const generic = {
  "sans-serif": "Arial, 'Liberation Sans', Helvetica, sans-serif",
  serif: "'Times New Roman', 'Liberation Serif', serif",
  monospace: "'Courier New', 'Liberation Mono', monospace",
  cursive: "'Segoe Script', 'Bradley Hand', cursive",
};

function fontOf({ style }: TextElement): CSSProperties {
  const name = (style.font_family ?? "").replace(/[^\p{L}\p{N} _-]/gu, "").trim();
  const twin = twins[name.toLowerCase().replace(/[ -]/g, "")];
  return {
    fontFamily: [name && `'${name}'`, twin, generic[style.font_category]]
      .filter(Boolean)
      .join(", "),
    fontSize: `${style.font_size}pt`,
    fontStyle: style.italic ? "italic" : "normal",
    fontWeight: style.bold ? "bold" : "normal",
    lineHeight: 1.2,
  };
}

/* ---------- Shapes ---------- */

const patterns: Record<string, [number, number]> = { dashed: [3, 2], dotted: [1, 1.5] };

function strokeOf(color: string | null, width: number, style: string, dash: number[] | null) {
  if (!color) return { stroke: "none" };
  const strong = Math.max(width, 0.25);
  const pattern = patterns[style];
  return {
    stroke: color,
    strokeDasharray: dash?.some(Boolean)
      ? dash.join(" ")
      : pattern?.map((length) => length * Math.max(strong, 0.75)).join(" "),
    // Never thinner than one pixel of the screen, as in PDF viewers. Otherwise fine lines fade.
    style: { strokeWidth: `max(${strong}px, calc(0.75px / var(--zoom, 1)))` },
  };
}

function shape(element: LineElement | RectElement | PathElement) {
  const opacity = element.opacity < 1 ? element.opacity : undefined;
  if (element.type === "line") return line(element, opacity);
  const stroke = strokeOf(element.stroke, element.stroke_width, element.stroke_style, element.dash);
  const fill = element.fill ?? "none";
  return element.type === "rect" ? (
    <rect
      key={element.id}
      {...element.bbox}
      rx={element.radius || undefined}
      fill={fill}
      opacity={opacity}
      {...stroke}
    />
  ) : (
    <path
      key={element.id}
      d={element.d}
      fill={fill}
      fillRule={element.fill_rule}
      opacity={opacity}
      {...stroke}
    />
  );
}

function line(element: LineElement, opacity?: number) {
  const { x1, y1, x2, y2, width } = element;
  const length = Math.hypot(x2 - x1, y2 - y1) || 1;
  const third = Math.max(width, 1.5) / 3;
  const parts = element.style === "double" ? [-third, third] : [0];
  return parts.map((offset) => {
    const x = (-(y2 - y1) / length) * offset;
    const y = ((x2 - x1) / length) * offset;
    return (
      <line
        key={`${element.id}${offset}`}
        x1={x1 + x}
        y1={y1 + y}
        x2={x2 + x}
        y2={y2 + y}
        opacity={opacity}
        {...strokeOf(element.color, offset ? third : width, element.style, element.dash)}
      />
    );
  });
}

function picture(element: ImageElement) {
  const { bbox, rotation } = element;
  const centre = `${bbox.x + bbox.width / 2} ${bbox.y + bbox.height / 2}`;
  return (
    <image
      key={element.id}
      {...bbox}
      preserveAspectRatio="none"
      href={serviceUrl(element.url!)}
      opacity={element.opacity < 1 ? element.opacity : undefined}
      transform={rotation ? `rotate(${rotation} ${centre})` : undefined}
    />
  );
}
