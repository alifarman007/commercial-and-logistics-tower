export type Role = "admin" | "member";

/** What the browser may know about the person who is signed in. */
export type User = { email: string; name: string; role: Role };

/** Admins see every tab, everybody else only these. To show a tab to everybody, add it here. */
const OPEN_TO_ALL = ["/", "/ocr-ai-agent"];

export const isWithin = (href: string, pathname: string) =>
  href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);

export const mayOpen = (role: Role, pathname: string) =>
  role === "admin" || OPEN_TO_ALL.some((href) => isWithin(href, pathname));
