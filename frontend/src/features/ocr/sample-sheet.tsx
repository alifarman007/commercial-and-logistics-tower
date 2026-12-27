import type { DocumentLayout, SampleDocument } from "@/data/documents";

type Slot = [x: number, y: number, width: number];

/** Where the fields stand on the paper. The sheet is an A4 page of 210 x 297. */
export const fieldSlots: Record<DocumentLayout, Slot[]> = {
  certificate: [
    [14, 44, 84],
    [112, 44, 84],
    [14, 70, 84],
    [112, 70, 84],
    [14, 96, 182],
    [14, 122, 84],
  ],
  table: [
    [14, 46, 84],
    [112, 46, 84],
    [14, 72, 84],
    [112, 72, 84],
    [14, 222, 84],
    [112, 222, 84],
  ],
  bill: [
    [15, 42, 84],
    [109, 42, 84],
    [15, 70, 84],
    [109, 70, 84],
    [15, 98, 84],
    [109, 98, 84],
  ],
  letter: [
    [14, 66, 130],
    [14, 92, 130],
    [14, 118, 130],
    [14, 144, 130],
    [14, 170, 130],
  ],
};

/** A drawn document with made-up values. Fields with `data-read` are marked as read. */
export function SampleSheet({ document }: { document: SampleDocument }) {
  const Layout = layouts[document.layout];
  return (
    <svg
      viewBox="0 0 210 297"
      aria-hidden
      className="block h-auto w-full rounded-xs font-sans shadow-[0_40px_80px_-30px_var(--color-shade),0_0_0_1px_var(--color-line)]"
    >
      <rect width="210" height="297" fill="#f3f5f5" />
      <text
        x="105"
        y="190"
        textAnchor="middle"
        transform="rotate(-38 105 170)"
        fontSize="50"
        letterSpacing="-2"
        fill="#0d1214"
        opacity=".05"
        className="font-display font-extrabold"
      >
        SAMPLE
      </text>
      <text
        x="14"
        y="27"
        fontSize="14"
        letterSpacing="-.5"
        fill="#0d1214"
        className="font-display font-[720]"
      >
        {document.title}
      </text>
      <Layout />
      {document.fields.map(({ label, value }, index) => {
        const [x, y, width] = fieldSlots[document.layout][index] ?? [0, 0, 0];
        return (
          <g key={label}>
            <rect
              data-field={index}
              x={x - 3}
              y={y - 7}
              width={width + 4}
              height="20"
              rx="2"
              className="fill-cyan/0 stroke-[#0aa7c4]/0 transition-[fill,stroke] duration-350 data-read:fill-cyan/28 data-read:stroke-[#0aa7c4]"
            />
            <text x={x} y={y - 1} fontSize="5.2" fill="#5c6a70">
              {label}
            </text>
            <text x={x} y={y + 8.5} fontSize="7.8" fill="#0d1214" className="font-semibold">
              {value}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

const rows = (count: number) => Array.from({ length: count }, (_, index) => index);

/** A grey line that stands for text. */
function Line({
  x,
  y,
  w,
  h = 2.6,
  fill = "#ccd3d6",
}: {
  x: number;
  y: number;
  w: number;
  h?: number;
  fill?: string;
}) {
  return <rect x={x} y={y} width={w} height={h} rx="1" fill={fill} />;
}

const layouts: Record<DocumentLayout, () => React.ReactNode> = {
  certificate: () => (
    <>
      <Line x={14} y={146} w={182} h={9} fill="#dfe4e6" />
      {rows(5).map((row) => (
        <g key={row}>
          <Line x={18} y={161 + row * 9} w={40} />
          <Line x={74} y={161 + row * 9} w={58} />
          <Line x={160} y={161 + row * 9} w={24} />
        </g>
      ))}
      <g fill="none" stroke="#7f9aa3">
        <circle cx="164" cy="247" r="22" strokeWidth="2" />
        <circle cx="164" cy="247" r="16" />
        <path d="M155 247l6 6 12-13" strokeWidth="2.5" />
      </g>
      <Line x={14} y={262} w={70} h={1} fill="#6b777d" />
      <Line x={14} y={268} w={38} />
      <path
        d="M18 256c8-14 12 6 18-4s8 8 16-2 10 4 16 0"
        fill="none"
        stroke="#1d3a78"
        strokeWidth="1.6"
      />
    </>
  ),
  table: () => (
    <>
      <Line x={14} y={98} w={182} h={12} fill="#1a2024" />
      {rows(9).map((row) => (
        <g key={row}>
          <Line x={14} y={121 + row * 10.5} w={182} h={0.5} fill="#dfe4e6" />
          <Line x={18} y={114.5 + row * 10.5} w={62 - (row % 3) * 12} />
          <Line x={104} y={114.5 + row * 10.5} w={22} />
          <Line x={138} y={114.5 + row * 10.5} w={18} />
          <Line x={172} y={114.5 + row * 10.5} w={20} />
        </g>
      ))}
      <Line x={14} y={254} w={92} />
      <Line x={14} y={261} w={70} />
    </>
  ),
  bill: () => (
    <>
      <g fill="none" stroke="#8d989d" strokeWidth=".8">
        <path d="M10 32h190v84H10zM104 32v84M10 60h190M10 88h190" />
        <path d="M10 122h190v64H10zM10 194h190v44H10z" />
      </g>
      {rows(6).map((row) => (
        <g key={row}>
          <Line x={14} y={130 + row * 9} w={24} />
          <Line x={56} y={130 + row * 9} w={84 - (row % 2) * 20} />
          <Line x={166} y={130 + row * 9} w={26} />
        </g>
      ))}
      <path
        d="M22 222h52l7-13H15zM30 208v-8h10v8M44 208v-8h10v8M58 208v-13h9v13"
        fill="none"
        stroke="#7f9aa3"
        strokeWidth="1.6"
      />
      <Line x={96} y={204} w={92} />
      <Line x={96} y={211} w={70} />
      <Line x={96} y={218} w={84} />
      <path d={barcode} fill="#1a2024" />
    </>
  ),
  letter: () => (
    <>
      <Line x={14} y={40} w={60} />
      <Line x={14} y={47} w={44} />
      <Line x={150} y={40} w={46} />
      <Line x={162} y={47} w={34} />
      {[182, 174, 182, 168, 92].map((width, row) => (
        <Line key={row} x={14} y={196 + row * 7} w={width} />
      ))}
      <g fill="none" stroke="#7f9aa3">
        <rect
          x="140"
          y="246"
          width="50"
          height="26"
          rx="3"
          strokeWidth="2"
          transform="rotate(-6 165 259)"
        />
        <path d="M148 262l34-4M148 256l24-3" strokeWidth="1.6" />
      </g>
      <Line x={14} y={266} w={62} h={1} fill="#6b777d" />
    </>
  ),
};

const barcode = (() => {
  const bars = [1, 2.2, 1, 3, 1.4];
  const gaps = [1.4, 1, 2.2, 1.2];
  let path = "";
  for (let index = 0, x = 120; x < 194; index++) {
    const width = bars[index % bars.length]!;
    path += `M${x.toFixed(1)} 250h${width}v24h-${width}z`;
    x += width + gaps[index % gaps.length]!;
  }
  return path;
})();
