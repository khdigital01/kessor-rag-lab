"use client";

import { useQuery } from "@tanstack/react-query";
import { FileText, Search } from "lucide-react";
import Link from "next/link";
import { Card, EmptyState, ErrorState, KV, LoadingBlock, PageHeader, ProgressBar, StatTile, StatusPill } from "@/components/ui";
import { apiGet } from "@/lib/api";
import { fmtBytes, fmtDate, fmtMs, fmtNumber, fmtPct } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { HealthCheck, Stats } from "@/lib/types";

function HealthRow({ name, check }: { name: string; check?: HealthCheck }) {
  const t = useT();
  const detail = (() => {
    if (!check) return "—";
    if (check.status !== "ok") return String(check.error ?? "unavailable");
    if (name === "database") return `pgvector ${String(check.pgvector ?? "")}`;
    if (name === "embedding") return `${String(check.model ?? "")} · ${String(check.revision ?? "")} · ${String(check.dimension ?? "")}d`;
    if (name === "worker") {
      const queues = (check.queues as Record<string, number>) ?? {};
      return `${String(check.workers ?? 0)} worker(s) · queues ${Object.entries(queues).map(([q, n]) => `${q}=${n}`).join(", ")}`;
    }
    return check.latency_ms !== undefined ? `${check.latency_ms} ms` : "";
  })();
  const label: Record<string, string> = { database: "PostgreSQL", redis: "Redis", storage: "Object storage", embedding: "Embedding service (BGE-M3, CPU)", worker: "Worker" };
  return (
    <li className="flex items-center justify-between gap-3 py-2" data-testid={`health-${name}`}>
      <div className="min-w-0">
        <div className="text-sm font-medium">{label[name] ?? name}</div>
        <div className="truncate text-xs text-muted">{detail}</div>
      </div>
      <StatusPill status={check?.status ?? "error"} label={t(check?.status ?? "error")} />
    </li>
  );
}

export default function DashboardPage() {
  const t = useT();
  const q = useQuery({ queryKey: ["stats"], queryFn: () => apiGet<Stats>("/stats"), refetchInterval: 15000 });
  if (q.isPending) return <LoadingBlock rows={6} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const s = q.data;
  const pipeline: [string, number][] = [
    [t("Document extraction"), s.pipeline.extraction_pct],
    [t("Chunking"), s.pipeline.chunking_pct],
    [t("Review"), s.pipeline.review_pct],
    [t("Embedding coverage"), s.pipeline.embedding_coverage_pct],
  ];
  return (
    <div className="space-y-5" data-testid="dashboard">
      <PageHeader title={t("Knowledge dashboard")} description={s.data_notice} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <StatTile label={t("Documents")} value={fmtNumber(s.documents)} hint={`${fmtNumber(s.indexed_documents)} indexed`} testId="stat-documents" />
        <StatTile label={t("Total chunks")} value={fmtNumber(s.total_chunks)} hint={`${fmtNumber(s.searchable_chunks)} searchable`} testId="stat-chunks" />
        <StatTile label={t("Embedded chunks")} value={fmtNumber(s.embedded_chunks)} testId="stat-embedded" />
        <StatTile label={t("Pending review")} value={fmtNumber(s.pending_review)} testId="stat-pending" />
        <StatTile label={t("Knowledge Bases")} value={fmtNumber(s.knowledge_bases)} />
        <StatTile label={t("Extracted documents")} value={fmtNumber(s.extracted_documents)} hint={s.quarantined_documents ? `${s.quarantined_documents} quarantined` : undefined} />
        <StatTile label={t("Approved chunks")} value={fmtNumber(s.approved_chunks)} />
        <StatTile label={t("Failed jobs")} value={fmtNumber(s.failed_jobs)} hint={`${s.running_jobs} running · ${s.queued_jobs} queued (30 days)`} />
      </div>
      <div className="grid gap-5 lg:grid-cols-3">
        <Card title={t("Knowledge processing pipeline")} className="lg:col-span-2">
          <ul className="space-y-4">
            {pipeline.map(([label, v]) => (
              <li key={label}>
                <div className="mb-1 flex justify-between text-sm">
                  <span>{label}</span>
                  <span className="tabular-nums">{fmtPct(v, 0)}</span>
                </div>
                <ProgressBar value={v} label={label} />
              </li>
            ))}
          </ul>
          <p className="mt-4 text-xs text-muted">
            {t("Vector storage")}: {fmtNumber(s.vector_count)} vectors · ≈ {fmtBytes(s.vector_storage_bytes_estimate)} (1024-dim float32, estimate)
          </p>
        </Card>
        <Card title={t("Service health")}>
          <ul className="divide-y divide-border">
            {["database", "embedding", "worker", "redis", "storage"].map((n) => (
              <HealthRow key={n} name={n} check={s.health[n]} />
            ))}
          </ul>
        </Card>
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title={t("Tokens and storage")} testId="dashboard-storage">
          <KV items={[
            [t("Searchable tokens"), s.searchable_tokens !== undefined ? `${fmtNumber(s.searchable_tokens)} (BGE-M3, actual)` : "—"],
            [t("Embeddings"), fmtNumber(s.vector_count)],
            [t("Vector storage"), s.vector_storage ? `${fmtBytes(s.vector_storage.raw_float32_bytes)} raw float32 · ${fmtBytes(s.vector_storage.pgvector_logical_bytes)} pgvector values (estimates)` : "—"],
            ...(s.storage ? ([
              [t("Database size"), `${fmtBytes(s.storage.database_bytes)} (measured, all organizations)`],
              ["chunk_embeddings", `${fmtBytes(s.storage.embeddings_table_bytes)} table + TOAST + indexes`],
              ["HNSW / FTS / identifiers", `${fmtBytes(s.storage.hnsw_index_bytes)} / ${fmtBytes(s.storage.fulltext_index_bytes)} / ${fmtBytes(s.storage.identifier_index_bytes)}`],
            ] as [string, string][]) : []),
          ]} />
        </Card>
        <Card title={t("Answers and security (30 days)")} testId="dashboard-llm">
          {s.llm_usage ? (
            <KV items={[
              [t("Scope"), s.llm_usage.scope],
              [t("Ask requests"), `${fmtNumber(s.llm_usage.requests)} · retrieval-only ${s.llm_usage.by_mode.retrieval_only ?? 0} · local ${s.llm_usage.by_mode.local_llm ?? 0} · external ${s.llm_usage.by_mode.external_llm ?? 0}`],
              [t("Denied by policy"), fmtNumber(s.llm_usage.denied)],
              [t("External transmissions"), `${fmtNumber(s.llm_usage.external_transmissions)}${s.llm_usage.mock_provider_requests ? ` (test mock provider: ${s.llm_usage.mock_provider_requests})` : ""}`],
              ...(s.security_events ? ([
                [t("Denied actions"), fmtNumber(s.security_events.denied_actions)],
                [t("Malware quarantined"), fmtNumber(s.security_events.malware_quarantined)],
              ] as [string, string][]) : []),
            ]} />
          ) : <EmptyState title={t("No data yet")} />}
        </Card>
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title={t("Recent documents")} actions={<Link className="text-sm text-primary hover:underline" href="/documents">{t("Documents")}</Link>}>
          {s.recent_documents.length === 0 ? (
            <EmptyState title={t("No data yet")} description="Upload a document to start." action={<Link className="text-sm text-primary hover:underline" href="/documents/upload">{t("Upload document")}</Link>} />
          ) : (
            <ul className="divide-y divide-border">
              {s.recent_documents.map((d) => (
                <li key={d.id} className="flex items-center gap-3 py-2">
                  <FileText className="size-4 shrink-0 text-muted" aria-hidden />
                  <Link href={`/documents/${d.id}`} className="min-w-0 flex-1 truncate text-sm hover:underline">
                    {d.title}
                  </Link>
                  <StatusPill status={d.status} />
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title={t("Recent searches")} actions={<Link className="text-sm text-primary hover:underline" href="/search-lab">{t("Search Lab")}</Link>}>
          {s.recent_searches.length === 0 ? (
            <EmptyState title={t("No data yet")} description="Your Search Lab queries appear here." />
          ) : (
            <ul className="divide-y divide-border">
              {s.recent_searches.map((r) => (
                <li key={r.id} className="flex items-center gap-3 py-2 text-sm">
                  <Search className="size-4 shrink-0 text-muted" aria-hidden />
                  <span className="min-w-0 flex-1 truncate">{r.query}</span>
                  <span className="text-xs text-muted">
                    {r.method} · {r.result_count} · {fmtMs(r.latency_ms)} · {fmtDate(r.created_at)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
