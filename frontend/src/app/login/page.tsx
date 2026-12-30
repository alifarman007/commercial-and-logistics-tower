import type { Metadata } from "next";
import { Brand } from "@/components/shell/brand";
import { ThemeSwitch } from "@/components/shell/theme-switch";
import { PageTitle } from "@/components/ui/page-title";
import { LoginForm } from "@/features/login/login-form";

export const metadata: Metadata = { title: "Sign in" };

export default async function LoginPage({ searchParams }: PageProps<"/login">) {
  const { next } = await searchParams;
  return (
    // It covers the whole window, also when a session ends while the menu is still there.
    <div className="fixed inset-0 z-40 flex flex-col overflow-y-auto bg-page p-2 desk:flex-row desk:p-3">
      <div className="on-nav flex shrink-0 items-center justify-between rounded-2xl bg-nav px-4 py-3 inset-ring inset-ring-rule desk:w-90 desk:flex-col desk:items-stretch desk:p-6">
        <Brand />
        <div className="flex items-center justify-between gap-2">
          <p className="hidden text-micro text-dim desk:block">Relentless pursuit of better</p>
          <ThemeSwitch />
        </div>
      </div>
      <div className="grid flex-1 place-items-center px-4 py-10">
        <div className="w-full max-w-100">
          <PageTitle text="Sign in" size="detail" />
          <p className="mt-4 mb-8 text-body text-soft">Use your Epic Group email.</p>
          <LoginForm next={typeof next === "string" ? next : "/"} />
        </div>
      </div>
    </div>
  );
}
