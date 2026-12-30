import type { NextRequest } from "next/server";
import { SESSION_COOKIE, userOf } from "@/lib/auth";

// The browser never talks to the OCR service itself. This server passes the requests on, so the
// key stays here and the service can run on any computer.
const service = (process.env.OCR_API_URL || "http://127.0.0.1:8001").replace(/\/+$/, "");
const key = process.env.OCR_API_KEY;

const known = /^(health|upload-rules|documents(\/[\w-]+)*)$/;
const sent = ["accept", "content-type", "content-length"];
const returned = [
  "content-disposition",
  "content-length",
  "content-security-policy",
  "content-type",
  "x-content-type-options",
];

// Until somebody allows other names, documents open only under the address localhost. This also stops websites that give this computer a name of their own.
const allowed = (process.env.OCR_ALLOWED_HOSTS ?? "").toLowerCase().split(/[\s,]+/);
const names = new Set(["localhost", "127.0.0.1", "[::1]", ...allowed.filter(Boolean)]);

const refuse = (status: number, code: string, message: string) =>
  Response.json({ error: { code, message } }, { status });

function pick(from: Headers, names: string[]) {
  const headers = new Headers();
  for (const name of names) {
    const value = from.get(name);
    if (value !== null) headers.set(name, value);
  }
  return headers;
}

/** The names under which this app was called. Behind another server there can be two. */
const namesOf = ({ headers }: NextRequest) =>
  ["host", "x-forwarded-host"]
    .flatMap((header) => headers.get(header)?.split(",") ?? [])
    .map((host) => host.trim().toLowerCase().replace(/:\d+$/, ""));

/** Other websites must not upload or delete anything through the browser of a person who works here. */
function isOwnPage(request: NextRequest) {
  const origin = request.headers.get("origin");
  if (!origin) return true;
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  return URL.canParse(origin) && new URL(origin).host === host;
}

async function pass(request: NextRequest, { params }: RouteContext<"/api/ocr/[...path]">) {
  const path = (await params).path.join("/");
  if (!known.test(path)) return refuse(404, "not_found", "This address does not exist.");
  if (!userOf(request.cookies.get(SESSION_COOKIE)?.value)) {
    return refuse(401, "signed_out", "You are signed out. Please reload the page and sign in.");
  }
  const stranger = namesOf(request).find((name) => !names.has(name));
  if (stranger !== undefined) {
    return refuse(
      403,
      "unknown_host",
      `Documents cannot be opened under the address ${stranger} yet. It has to be added to OCR_ALLOWED_HOSTS, see the README of the frontend.`,
    );
  }
  if (request.method !== "GET" && !isOwnPage(request)) {
    return refuse(403, "unknown_origin", "Only pages of this app can do that.");
  }

  const headers = pick(request.headers, sent);
  headers.set("accept-encoding", "identity"); // this server compresses the answer itself
  if (key) headers.set("x-api-key", key);
  try {
    const answer = await fetch(`${service}/api/v1/${path}${request.nextUrl.search}`, {
      method: request.method,
      headers,
      body: request.body,
      duplex: "half",
      cache: "no-store",
      redirect: "manual",
      signal: request.signal,
    } as RequestInit);
    const back = pick(answer.headers, returned);
    back.set("cache-control", "no-store"); // nothing of a deleted document stays in the browser
    return new Response(answer.body, { status: answer.status, headers: back });
  } catch {
    return refuse(502, "service_offline", "The OCR service does not answer.");
  }
}

export { pass as DELETE, pass as GET, pass as POST };
