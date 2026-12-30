"use client";

import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";

const field =
  "mt-2 block h-12 w-full rounded-md bg-panel px-3.5 text-body text-ink inset-ring inset-ring-edge";

export function LoginForm({ next }: { next: string }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      const answer = await fetch("/api/session", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ email: form.get("email"), password: form.get("password") }),
      });
      if (answer.ok) {
        // Loads the app fresh, so the menu fits the person. The origin in front keeps people on this site.
        window.location.replace(location.origin + (next.startsWith("/") ? next : "/"));
        return;
      }
      setError(((await answer.json()) as { error: string }).error);
    } catch {
      setError("The app does not answer. Please try again.");
    }
    setBusy(false);
  };

  return (
    <form method="post" onSubmit={submit} className="flex flex-col gap-5">
      <label className="text-small font-[620] text-ink">
        Email
        <input
          name="email"
          type="email"
          autoComplete="username"
          required
          autoFocus
          className={field}
        />
      </label>
      <label className="text-small font-[620] text-ink">
        Password
        <input
          name="password"
          type="password"
          autoComplete="current-password"
          required
          className={field}
        />
      </label>
      <p role="alert" className="text-small text-stop empty:hidden">
        {error}
      </p>
      <Button type="submit" look="accent" disabled={busy} className="disabled:opacity-60">
        {busy ? "Signing in…" : "Sign in"}
      </Button>
    </form>
  );
}
