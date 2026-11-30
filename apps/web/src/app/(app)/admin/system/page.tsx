"use client";

import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Card, ErrorState, KV, LoadingBlock, PageHeader, StatusPill } from "@/components/ui";
import { apiGet } from "@/lib/api";
import { useT } from "@/lib/i18n";
import type { HealthCheck } from "@/lib/types";

interface SystemInfo {
  environment: string;
  public_base_url: string;
  postgres: string;
  pgvector: string;
  database_size: string;
  vector_index_size: string;
  embedding_model: Record<string, unknown> | null;
  queues: Record<string, number>;
  search_defaults: Record<string, number>;
  health: Record<string, HealthCheck>;
}

export default function SystemPage() {
  const t = useT();
  const q = useQuery({ queryKey: ["admin-system"], queryFn: () => apiGet<SystemInfo>("/admin/system"), refetchInterval: 15000 });
  if (q.isPending) return <LoadingBlock rows={8} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const s = q.data;
  return (
    <div className="space-y-5">
      <PageHeader title={t("System")} description={`${s.environment} · ${s.public_base_url}`} />
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Database">
          <KV items={[["PostgreSQL", s.postgres], ["pgvector", s.pgvector], ["Database size", s.database_size], ["Vector table and index", s.vector_index_size]]} />
        </Card>
        <Card title="Embedding model">
          {s.embedding_model ? <KV items={Object.entries(s.embedding_model).map(([k, v]) => [k, typeof v === "string" && v.length > 40 ? <code key={k} className="break-all text-xs">{v}</code> : String(v)] as [string, ReactNode])} /> : <p className="text-sm text-danger">Embedding service unreachable.</p>}
        </Card>
        <Card title="Queues and search defaults">
          <KV items={[...Object.entries(s.queues).map(([k, v]) => [`queue ${k}`, String(v)] as [string, string]), ...Object.entries(s.search_defaults).map(([k, v]) => [k.replaceAll("_", " "), String(v)] as [string, string])]} />
        </Card>
        <Card title={t("Service health")}>
          <ul className="divide-y divide-border">
            {Object.entries(s.health).map(([k, v]) => (
              <li key={k} className="flex items-center justify-between py-2 text-sm"><span>{k}</span><span className="flex items-center gap-2 text-xs text-muted">{v.latency_ms !== undefined && `${v.latency_ms} ms`}<StatusPill status={v.status} /></span></li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  );
}
