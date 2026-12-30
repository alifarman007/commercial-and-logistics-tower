import { NextResponse, type NextRequest } from "next/server";
import { mayOpen } from "@/lib/access";
import { SESSION_COOKIE, userOf } from "@/lib/auth";

/** Every page needs a sign-in, and the hidden tabs an admin. */
export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const user = userOf(request.cookies.get(SESSION_COOKIE)?.value);
  const goTo = (path: string) => NextResponse.redirect(new URL(path, request.url));

  if (pathname === "/login") return user ? goTo("/") : NextResponse.next();
  if (!user) {
    return goTo(
      pathname === "/" ? "/login" : `/login?next=${encodeURIComponent(pathname + search)}`,
    );
  }
  return mayOpen(user.role, pathname) ? NextResponse.next() : goTo("/");
}

// The API checks the session itself: what passes through here is held in memory and cut off at
// 10 MB, which would break big uploads. A new API route has to call `userOf` as well.
export const config = { matcher: ["/((?!api/|_next/|brand/|icon\\.svg$).*)"] };
