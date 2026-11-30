"use client";

import { useQuery } from "@tanstack/react-query";
import { apiGet } from "./api";
import type { DocumentItem, KnowledgeBase, Page } from "./types";

export const PROCESSING = new Set(["uploaded", "scanning", "extracting", "extracted", "chunking", "embedding", "approved"]);

export function useKnowledgeBases() {
  return useQuery({
    queryKey: ["kbs"],
    queryFn: () => apiGet<Page<KnowledgeBase>>("/knowledge-bases", { limit: 500 }),
  });
}

export function useDocuments(params: Record<string, string | number | boolean | undefined>, opts?: { poll?: boolean; enabled?: boolean }) {
  return useQuery({
    queryKey: ["documents", params],
    queryFn: () => apiGet<Page<DocumentItem>>("/documents", params),
    enabled: opts?.enabled ?? true,
    refetchInterval: (q) => (opts?.poll !== false && q.state.data?.items.some((d) => PROCESSING.has(d.status)) ? 3000 : false),
  });
}
