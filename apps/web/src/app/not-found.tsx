import Link from "next/link";
import { BRAND, BrandMark } from "@/components/brand";

export default function NotFound() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-3 p-6 text-center">
      <BrandMark className="size-12" title={BRAND.name} />
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <p className="text-sm text-muted">The page does not exist or you do not have access to it.</p>
      <Link href="/" className="text-sm text-primary hover:underline">
        Go to {BRAND.name}
      </Link>
      <p className="mt-6 text-xs text-muted">
        {BRAND.websiteLabel} · {BRAND.footer}
      </p>
    </main>
  );
}
