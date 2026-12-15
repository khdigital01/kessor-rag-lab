import type { Metadata } from "next";
import type { ReactNode } from "react";
import { THEME_INIT_SCRIPT } from "@/lib/theme";
import { Providers } from "./providers";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "KESSOR RAG Lab", template: "%s · KESSOR RAG Lab" },
  description:
    "KESSOR RAG Lab (Education Edition): a self-hosted, Docker-based lab for learning Retrieval-Augmented Generation hands-on. Learn. Build. Secure. Share.",
  applicationName: "KESSOR RAG Lab",
  icons: { icon: "/favicon.svg" },
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
