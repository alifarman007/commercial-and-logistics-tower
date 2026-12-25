import type { Box, PageElement } from "./types";

/** The upright box around a box that is turned around its centre. */
export function turned(box: Box, degrees: number): Box {
  if (!degrees) return box;
  const cos = Math.abs(Math.cos((degrees * Math.PI) / 180));
  const sin = Math.abs(Math.sin((degrees * Math.PI) / 180));
  const width = box.width * cos + box.height * sin;
  const height = box.width * sin + box.height * cos;
  return {
    x: box.x + (box.width - width) / 2,
    y: box.y + (box.height - height) / 2,
    width,
    height,
  };
}

const grown = ({ x, y, width, height }: Box, by: number): Box => ({
  x: x - by,
  y: y - by,
  width: width + 2 * by,
  height: height + 2 * by,
});

/** The area that an element can cover, including the width of its lines. */
export function extentOf(element: PageElement): Box {
  switch (element.type) {
    case "text":
    case "image":
      return turned(element.bbox, element.rotation);
    case "line":
      return grown(
        {
          x: Math.min(element.x1, element.x2),
          y: Math.min(element.y1, element.y2),
          width: Math.abs(element.x2 - element.x1),
          height: Math.abs(element.y2 - element.y1),
        },
        Math.max(element.width, 1.5),
      );
    default:
      return grown(element.bbox, element.stroke_width);
  }
}

export function around(boxes: Box[]): Box | null {
  if (!boxes.length) return null;
  const x = Math.min(...boxes.map((box) => box.x));
  const y = Math.min(...boxes.map((box) => box.y));
  const right = Math.max(...boxes.map((box) => box.x + box.width));
  const bottom = Math.max(...boxes.map((box) => box.y + box.height));
  return { x, y, width: right - x, height: bottom - y };
}

export const contains = (box: Box, x: number, y: number, room = 0) =>
  x >= box.x - room &&
  x <= box.x + box.width + room &&
  y >= box.y - room &&
  y <= box.y + box.height + room;
