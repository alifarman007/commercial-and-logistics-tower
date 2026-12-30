import { createHash, createHmac, timingSafeEqual } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { Role, User } from "./access";

// Only for the server. The people are in auth.local.json, which is never committed. It is read
// every time, so a change counts at once and nobody has to restart the app.
type Account = User & { password: string };
type Accounts = { secret: string; users: Account[] };

export const SESSION_COOKIE = "cl-session";
export const SESSION_SECONDS = 7 * 24 * 60 * 60;

const roles: Role[] = ["admin", "member"];

function readAccounts(): Accounts {
  const path = join(process.cwd(), "auth.local.json");
  const { secret, users } = JSON.parse(readFileSync(path, "utf8")) as Accounts;
  if (typeof secret !== "string" || secret.length < 32) {
    throw new Error("auth.local.json needs a secret of at least 32 characters");
  }
  // An account without a password or with an unknown role cannot be used.
  return { secret, users: users.filter((user) => user.password && roles.includes(user.role)) };
}

/** Without a usable file nobody gets in. */
function accountsOrNull() {
  try {
    return readAccounts();
  } catch (error) {
    console.error("Sign-in does not work:", error instanceof Error ? error.message : error);
    return null;
  }
}

const same = (one: string, other: string) => {
  const digest = (text: string) => createHash("sha256").update(text).digest();
  return timingSafeEqual(digest(one), digest(other));
};

const find = ({ users }: Accounts, email: string) =>
  users.find((user) => user.email.toLowerCase() === email.trim().toLowerCase());

// The password is part of the signature, so a new password ends the old sessions.
const sign = (secret: string, account: Account, expires: number) =>
  createHmac("sha256", secret)
    .update(JSON.stringify([account.email.toLowerCase(), expires, account.password]))
    .digest("base64url");

/** The value for the session cookie, or why there is none. */
export function signIn(email: string, password: string): { token: string } | { error: string } {
  const accounts = accountsOrNull();
  if (!accounts) return { error: "Sign-in is not set up on this server yet." };
  const account = find(accounts, email);
  if (!same(password, account?.password ?? "") || !account) {
    return { error: "The email or the password is not right." };
  }
  const expires = Math.floor(Date.now() / 1000) + SESSION_SECONDS;
  const who = Buffer.from(account.email).toString("base64url");
  return { token: `${who}.${expires}.${sign(accounts.secret, account, expires)}` };
}

/** Who a session cookie belongs to. Null when it is missing, too old or not ours. */
export function userOf(token: string | undefined): User | null {
  const [who, until, signature, ...more] = token?.split(".") ?? [];
  if (!who || !until || !signature || more.length) return null;
  const expires = Number(until);
  if (!(expires > Date.now() / 1000)) return null;
  const accounts = accountsOrNull();
  const account = accounts && find(accounts, Buffer.from(who, "base64url").toString());
  if (!account || !same(signature, sign(accounts.secret, account, expires))) return null;
  return { email: account.email, name: account.name, role: account.role };
}
