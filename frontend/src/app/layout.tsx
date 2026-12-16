import type { Metadata, Viewport } from "next";
import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import { Toaster } from "sonner";

import { ThemeProvider } from "@/components/theme-provider";
import { TooltipProvider } from "@/components/ui/tooltip";
import { SITE_URL } from "@/lib/config";

import "./globals.css";

const description =
  "Ask questions about Indian listed companies. FilingLens plans, searches annual reports, does the maths in code, verifies every number against its cited page, and answers with page-level citations.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: "FilingLens — verified answers from annual reports", template: "%s · FilingLens" },
  description,
  openGraph: {
    title: "FilingLens — verified answers from annual reports",
    description,
    type: "website",
    siteName: "FilingLens",
  },
  twitter: { card: "summary_large_image", title: "FilingLens", description },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#121417" },
    { media: "(prefers-color-scheme: light)", color: "#fcfcfd" },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning className={`${GeistSans.variable} ${GeistMono.variable}`}>
      <body className="min-h-dvh font-sans">
        <a
          href="#main"
          className="bg-primary text-primary-foreground sr-only z-50 rounded-md px-3 py-2 focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
        >
          Skip to content
        </a>
        <ThemeProvider>
          <TooltipProvider>
            {children}
            <Toaster position="bottom-right" richColors closeButton />
          </TooltipProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
