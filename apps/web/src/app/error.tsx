"use client";

import Link from "next/link";
import { BRAND, BrandMark } from "@/components/brand";

/** Shown when a page throws while rendering. No error details are displayed to the user. */
export default function ErrorPage({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-3 p-6 text-center" role="alert">
      <BrandMark className="size-12" title={BRAND.name} />
      <h1 className="text-2xl font-semibold">Something went wrong</h1>
      <p className="text-sm text-muted">The page could not be displayed. Try again, or go back to the start page.</p>
      <div className="flex gap-4 text-sm">
        <button type="button" onClick={reset} className="text-primary hover:underline">
          Try again
        </button>
        <Link href="/" className="text-primary hover:underline">
          Go to {BRAND.name}
        </Link>
      </div>
    </main>
  );
}
