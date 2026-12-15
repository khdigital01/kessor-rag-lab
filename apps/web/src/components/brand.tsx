"use client";

import { useI18n } from "@/lib/i18n";

/** KESSOR RAG Lab identity (user-facing names). Internal legacy identifiers are listed in docs/BRANDING.md. */
export const BRAND = {
  name: "KESSOR RAG Lab",
  fullName: "KESSOR RAG Practical Lab Kit",
  edition: "Education Edition",
  website: "https://kessor.net",
  websiteLabel: "KESSOR.NET",
  tagline: "Learn. Build. Secure. Share.",
  slogan: "Build Your Own AI. Own Your Data.",
  footer: "Independent Technology & Knowledge Sharing",
} as const;

/**
 * Logo mark: a "K" whose arms end in two vector nodes (documents → vectors → answers).
 * `framed` draws the navy tile (login page, favicon); without it the glyph sits on the navy header.
 */
export function BrandMark({ className, framed = true, title }: { className?: string; framed?: boolean; title?: string }) {
  return (
    <svg
      viewBox="0 0 64 64"
      className={className}
      role={title ? "img" : undefined}
      aria-label={title}
      aria-hidden={title ? undefined : true}
      focusable="false"
    >
      {framed && <rect width="64" height="64" rx="14" fill="#102B49" />}
      <path d="M21 15v34" fill="none" stroke="#FFFFFF" strokeWidth="6" strokeLinecap="round" />
      <path d="M25 32 42 18M25 32l17 14" fill="none" stroke="#91CEFF" strokeWidth="5" strokeLinecap="round" />
      <circle cx="44" cy="17" r="5.5" fill="#2563EB" stroke="#FFFFFF" strokeWidth="2.5" />
      <circle cx="44" cy="47" r="5.5" fill="#2563EB" stroke="#FFFFFF" strokeWidth="2.5" />
    </svg>
  );
}

/** "KESSOR.NET · Independent Technology & Knowledge Sharing" */
export function BrandFooter({ className }: { className?: string }) {
  const { t } = useI18n();
  return (
    <footer className={className} data-testid="brand-footer">
      <a href={BRAND.website} target="_blank" rel="noopener noreferrer" className="font-medium hover:underline">
        {BRAND.websiteLabel}
      </a>{" "}
      · {t(BRAND.footer)}
    </footer>
  );
}
