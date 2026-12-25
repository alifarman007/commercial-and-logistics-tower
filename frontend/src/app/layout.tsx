import type { Metadata, Viewport } from "next";
import { BlueprintProvider } from "@/components/shell/blueprint-panel";
import { Dock } from "@/components/shell/dock";
import { Sidebar } from "@/components/shell/sidebar";
import { TopBar } from "@/components/shell/top-bar";
import { geist, geistMono, martianGrotesk } from "@/fonts";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "C & L Tower", template: "%s | C & L Tower" },
  description: "Commercial and logistics automation control center for Epic Group.",
  robots: { index: false, follow: false }, // internal tool
};

export const viewport: Viewport = { themeColor: "#07101b", colorScheme: "dark" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${martianGrotesk.variable} ${geist.variable} ${geistMono.variable}`}
      suppressHydrationWarning // `data-paused` is set on this element in the browser
    >
      <body>
        <a
          href="#main"
          className="fixed top-2 left-2 z-50 -translate-y-20 rounded-md bg-cyan px-4 py-2 font-semibold text-on-cyan focus:translate-y-0"
        >
          Skip to content
        </a>
        <BlueprintProvider>
          <div className="min-h-dvh desk:grid desk:grid-cols-[18.75rem_minmax(0,1fr)]">
            <Sidebar />
            <div className="min-w-0">
              <TopBar />
              <main id="main">{children}</main>
            </div>
          </div>
          <Dock />
        </BlueprintProvider>
      </body>
    </html>
  );
}
