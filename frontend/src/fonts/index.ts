import localFont from "next/font/local";

// Headings. Weight 100 to 1000, width 75% to 200%.
export const martianGrotesk = localFont({
  src: "./martian-grotesk/MartianGrotesk-Variable.woff2",
  variable: "--font-martian",
  weight: "100 1000",
  display: "swap",
  declarations: [{ prop: "font-stretch", value: "75% 200%" }],
});

// Body text, tables and numbers. Martian Grotesk digits are not equal width,
// so columns only line up in Geist with tabular-nums.
export const geist = localFont({
  src: "./geist/Geist-Variable.woff2",
  variable: "--font-geist",
  weight: "100 900",
  display: "swap",
});
