import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { THEME_BOOT_SCRIPT } from "@/lib/themes";
import "./globals.css";

// One typeface across the whole app (landing, sign-in, dashboard, platform),
// with a mono companion for codes and figures (7 Dec 2026).
const geist = Geist({ subsets: ["latin"], variable: "--font-geist", display: "swap" });
const geistMono = Geist_Mono({ subsets: ["latin"], variable: "--font-geist-mono", display: "swap" });

// Icons come from the app/ files: favicon.ico (16/32/48), icon.svg and apple-icon.png.
export const metadata: Metadata = {
  title: { default: "Kitchen Copilot", template: "%s · Kitchen Copilot" },
  description: "Kitchen and mess management with an AI copilot: inventory, purchases, menus, consumption, waste and headcount.",
  applicationName: "Kitchen Copilot",
};

export const viewport: Viewport = {
  themeColor: "#f5f0e6",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    // The saved colour theme is set on <html> before hydration.
    <html lang="en" className={`${geist.variable} ${geistMono.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOT_SCRIPT }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
