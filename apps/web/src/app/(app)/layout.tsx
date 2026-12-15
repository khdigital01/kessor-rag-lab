"use client";

import type { ReactNode } from "react";
import { BRAND, BrandMark } from "@/components/brand";
import { AppShell } from "@/components/shell";
import { Skeleton } from "@/components/ui";
import { AuthGate } from "@/lib/auth";

function Loading() {
  return (
    <div className="flex min-h-screen items-center justify-center p-8" role="status" aria-live="polite">
      <div className="w-full max-w-md space-y-3">
        <div className="mb-4 flex items-center gap-2 text-sm font-medium text-muted">
          <BrandMark className="size-6" />
          {BRAND.name}
        </div>
        <Skeleton className="h-6 w-1/2" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-5/6" />
        <span className="sr-only">Loading…</span>
      </div>
    </div>
  );
}

export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <AuthGate fallback={<Loading />}>
      <AppShell>{children}</AppShell>
    </AuthGate>
  );
}
