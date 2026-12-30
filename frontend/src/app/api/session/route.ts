import { NextResponse, type NextRequest } from "next/server";
import { SESSION_COOKIE, SESSION_SECONDS, signIn } from "@/lib/auth";

// Not server actions: those draw the page again as soon as the cookie changes, which takes the form
// away before it can open the app.

const refuse = (status: number, error: string) => NextResponse.json({ error }, { status });

/** Signs in. */
export async function POST(request: NextRequest) {
  // Other websites cannot send JSON here without asking first, and the answer to that is no.
  if (!request.headers.get("content-type")?.startsWith("application/json")) {
    return refuse(415, "Only JSON is accepted.");
  }
  const body: unknown = await request.json().catch(() => null);
  const { email, password } = (body ?? {}) as Record<string, unknown>;
  if (typeof email !== "string" || typeof password !== "string") {
    return refuse(400, "Please fill in the email and the password.");
  }
  const result = signIn(email, password);
  if ("error" in result) return refuse(401, result.error);

  const answer = new NextResponse(null, { status: 204 });
  answer.cookies.set(SESSION_COOKIE, result.token, {
    httpOnly: true,
    sameSite: "lax",
    secure: request.headers.get("x-forwarded-proto") === "https",
    path: "/",
    maxAge: SESSION_SECONDS,
  });
  return answer;
}

/** Signs out. */
export function DELETE() {
  const answer = new NextResponse(null, { status: 204 });
  answer.cookies.delete(SESSION_COOKIE);
  return answer;
}
