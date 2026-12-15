"use client";

import clsx from "clsx";
import { Binary, Network, Scissors, Search, ShieldCheck, Workflow } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { BRAND } from "@/components/brand";
import { Badge } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

interface Tile {
  key: string;
  label: string;
  description: string;
  icon: ReactNode;
  /** Undefined for planned modules that have no page yet. */
  href?: string;
  perm?: string;
  status?: "basic" | "planned";
}

const TILES: Tile[] = [
  {
    key: "tokenizer",
    label: "Tokenizer",
    description: "See the real BGE-M3 tokens, token IDs and vocabulary scores for any text.",
    icon: <Binary className="size-5" />,
    href: "/learning-lab?tab=tokenizer",
    perm: "search.execute",
  },
  {
    key: "chunking",
    label: "Chunking",
    description: "Split a document by tokens and compare chunk sizes and overlap.",
    icon: <Scissors className="size-5" />,
    href: "/chunking-studio",
    perm: "chunk.preview",
  },
  {
    key: "embeddings",
    label: "Embeddings",
    description: "Turn text into 1,024-dimensional vectors and compare cosine similarity.",
    icon: <Network className="size-5" />,
    href: "/learning-lab?tab=embedding",
    perm: "search.execute",
  },
  {
    key: "hybrid",
    label: "Hybrid Search",
    description: "Compare keyword, semantic and hybrid results and the RRF score of each chunk.",
    icon: <Search className="size-5" />,
    href: "/search-lab",
    perm: "search.execute",
  },
  {
    key: "masking",
    label: "Data Masking",
    description: "Preview how passwords, keys and personal data are redacted before any model call.",
    icon: <ShieldCheck className="size-5" />,
    href: "/ask",
    perm: "search.execute",
    status: "basic",
  },
  {
    key: "orchestration",
    label: "AI Orchestration",
    description: "Multi-step agents and workflows. Today the Ask page shows the fixed retrieval pipeline and its trace.",
    icon: <Workflow className="size-5" />,
    status: "planned",
  },
];

export default function WelcomePage() {
  const { can } = useAuth();
  const { t } = useI18n();

  const tile = (x: Tile) => {
    const allowed = !!x.href && (!x.perm || can(x.perm));
    const body = (
      <>
        <span className="text-primary" aria-hidden>
          {x.icon}
        </span>
        <span className="flex items-center gap-1.5 font-medium">
          {t(x.label)}
          {x.status === "basic" && <Badge tone="primary">{t("Basic")}</Badge>}
          {x.status === "planned" && <Badge tone="neutral">{t("Planned")}</Badge>}
        </span>
        <span className="text-xs text-muted">{t(x.description)}</span>
        {x.href && !allowed && <span className="text-xs text-muted">{t("Your role does not include this lab.")}</span>}
      </>
    );
    const cls = "flex h-full flex-col items-center gap-2 rounded-xl border border-border bg-surface px-4 py-5 text-center";
    return (
      <li key={x.key}>
        {allowed ? (
          <Link
            href={x.href!}
            className={clsx(cls, "transition-colors hover:border-primary/60 hover:bg-primary/5 focus-visible:outline-2 focus-visible:outline-primary")}
            data-testid={`welcome-tile-${x.key}`}
          >
            {body}
          </Link>
        ) : (
          <div className={clsx(cls, "opacity-70")} data-testid={`welcome-tile-${x.key}`} aria-disabled="true">
            {body}
          </div>
        )}
      </li>
    );
  };

  return (
    <div className="mx-auto max-w-4xl" data-testid="welcome">
      <h1 className="text-2xl font-semibold tracking-tight">{t("Welcome to {name}", { name: BRAND.name })}</h1>
      <p className="mt-1 text-sm text-muted">{t("Explore how Retrieval-Augmented Generation works.")}</p>
      <ul className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">{TILES.map(tile)}</ul>
      <div className="mt-6 border-t border-border pt-4 text-sm text-muted">
        <p>{t("Learn by doing — from documents to intelligent answers.")}</p>
        <p className="mt-1 font-medium text-fg">{t(BRAND.tagline)}</p>
      </div>
    </div>
  );
}
