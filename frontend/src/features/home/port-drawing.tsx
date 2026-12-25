import type { ReactNode } from "react";
import { cx } from "@/lib/cx";

// A line drawing of a quay. The crane takes the accent container from the ship to the yard, again and
// again. The way it moves is in globals.css (crane-*), and it stops while Live monitoring is paused.

const still = "paused:[animation-play-state:paused]";

const BOX = { w: 46, h: 20 };

function Box({ x, y, accent }: { x: number; y: number; accent?: boolean }) {
  const ribs = [9, 16, 23, 30, 37].map((rib) => `M${x + rib} ${y + 5}v10`).join("");
  return (
    <g className={accent ? "fill-cyan/15 stroke-cyan" : "fill-panel"}>
      <rect x={x} y={y} width={BOX.w} height={BOX.h} />
      <path d={ribs} opacity={accent ? 0.7 : 0.5} />
    </g>
  );
}

/** Columns of containers standing on `ground`. Each number is the height of a column. */
function Stack({
  x,
  ground,
  heights,
}: {
  x: number;
  ground: number;
  heights: number[];
}): ReactNode {
  return heights.flatMap((height, column) =>
    Array.from({ length: height }, (_, row) => (
      <Box key={`${column}-${row}`} x={x + column * (BOX.w + 2)} y={ground - (row + 1) * BOX.h} />
    )),
  );
}

export function PortDrawing() {
  return (
    <svg
      viewBox="0 0 900 560"
      role="img"
      aria-label="Line drawing of a harbour crane lifting one container from a ship"
      className="h-auto w-full fill-none stroke-[#48667f] stroke-[1.5]"
    >
      {/* ship */}
      <Stack x={62} ground={392} heights={[2, 3, 4, 4, 3, 1]} />
      <path d="M20 392H372L356 470H52Z" className="fill-panel" />
      <path d="M34 414H368M44 440H362" opacity=".5" />
      {/* water */}
      <path d="M0 470H396" />
      <path
        d="M24 484h80M150 484h110M300 484h60M56 498h110M230 498h90"
        opacity=".45"
        className={cx("animate-water", still)}
      />

      {/* quay */}
      <path d="M396 452H900M396 452V560" />
      <path
        d={Array.from({ length: 25 }, (_, index) => `M${412 + index * 20} 452l-12 14`).join("")}
        opacity=".4"
      />

      {/* crane: legs, portal, boom, mast and stays */}
      <path d="M436 452V176M446 452V176M586 452V176M596 452V176" />
      <path d="M446 316H586M446 326H586M446 326L586 440M586 326L446 440" />
      <path d="M96 164H760M96 176H760M96 164V176M760 164V176" />
      <path
        d={Array.from({ length: 41 }, (_, index) =>
          index % 2 ? `L${100 + index * 16} 164` : `${index ? "L" : "M"}${100 + index * 16} 176`,
        ).join("")}
        opacity=".5"
      />
      <path d="M441 164L500 52L591 164M500 52L112 164M500 52L290 164M500 52L744 164" />
      <path d="M494 52h12M424 452h34M574 452h34" strokeWidth="3" />
      <rect x="640" y="140" width="72" height="24" className="fill-panel" />

      {/* yard */}
      <Stack x={640} ground={452} heights={[1, 3, 4, 3]} />

      {/* the container, and the trolley with its ropes. They follow the same timing. */}
      <g className={cx("animate-crane-cargo", still)}>
        <Box x={302} y={352} accent />
      </g>
      <g className={cx("animate-crane-trolley", still)}>
        <clipPath id="below-trolley">
          <path d="M290 185h70v300h-70z" />
        </clipPath>
        <g clipPath="url(#below-trolley)">
          <g className={cx("animate-crane-hoist", still)}>
            <path d="M309 60V346M341 60V346" />
            <path d="M299 346h52v6h-52z" className="fill-panel" />
          </g>
        </g>
        <rect x="303" y="176" width="44" height="9" className="fill-panel" />
      </g>
    </svg>
  );
}
