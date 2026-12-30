import type { Metadata, Viewport } from "next";
import { cookies } from "next/headers";
import { Intro } from "@/components/intro/intro";
import { IntroScript } from "@/components/intro/intro-script";
import { BlueprintProvider } from "@/components/shell/blueprint-panel";
import { Dock } from "@/components/shell/dock";
import { Sidebar } from "@/components/shell/sidebar";
import { ThemeScript } from "@/components/shell/theme-script";
import { TopBar } from "@/components/shell/top-bar";
import { UserProvider } from "@/components/shell/user";
import { geist, geistMono, martianGrotesk } from "@/fonts";
import { SESSION_COOKIE, userOf } from "@/lib/auth";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "C & L Tower", template: "%s | C & L Tower" },
  description: "Commercial and logistics automation control center for Epic Group.",
  robots: { index: false, follow: false }, // internal tool
};

export const viewport: Viewport = { themeColor: "#07101b" };

export default async function RootLayout({ children }: LayoutProps<"/">) {
  // Nobody is signed in only on the sign-in page, see proxy.ts. It has no menu and no opening.
  const user = userOf((await cookies()).get(SESSION_COOKIE)?.value);
  return (
    <html
      lang="en"
      className={`${martianGrotesk.variable} ${geist.variable} ${geistMono.variable}`}
      suppressHydrationWarning // `data-theme`, `data-paused` and `data-intro` are set on this element in the browser
    >
      <head>
        <ThemeScript />
        {user && <IntroScript />}
      </head>
      <body>
        {user ? (
          <>
            <Intro />
            <a
              href="#main"
              className="fixed top-2 left-2 z-50 -translate-y-20 rounded-md bg-cyan px-4 py-2 font-semibold text-on-cyan focus:translate-y-0"
            >
              Skip to content
            </a>
            <UserProvider user={user}>
              <BlueprintProvider>
                <div className="min-h-dvh desk:grid desk:grid-cols-[19.25rem_minmax(0,1fr)]">
                  <Sidebar />
                  <div className="min-w-0">
                    <TopBar />
                    <main id="main">{children}</main>
                  </div>
                </div>
                <Dock />
              </BlueprintProvider>
            </UserProvider>
          </>
        ) : (
          <main id="main">{children}</main>
        )}
      </body>
    </html>
  );
}
