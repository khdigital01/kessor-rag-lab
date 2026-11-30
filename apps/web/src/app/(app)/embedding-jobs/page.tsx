"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingBlock, PageHeader, ProgressBar, StatusPill, Table } from "@/components/ui";
import { apiGet } from "@/lib/api";
import { fmtDate, fmtMs, fmtNumber } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { Page } from "@/lib/types";

interface EmbeddingModelRow {
  id: string; key: string; model_name: string; revision: string; dimension: number; normalization: string; distance_metric: string;
  max_tokens: number; pooling: string | null; is_active: boolean; provider: string; vectors: number;
  service: { reachable: boolean; loaded: boolean; revision_matches: boolean; device: string | null };
}
interface EmbeddingJobRow {
  id: string; job_id: string; document_id: string | null; document_title: string | null; chunk_set_id: string | null; model: string;
  status: string; stage: string | null; progress: number; total_chunks: number; embedded_chunks: number; reused_chunks: number;
  failed_chunks: number; publish_on_complete: boolean; duration_ms: number | null; error: string | null; created_at: string; finished_at: string | null;
}

export default function EmbeddingJobsPage() {
  const t = useT();
  const [offset, setOffset] = useState(0);
  const models = useQuery({ queryKey: ["embedding-models"], queryFn: () => apiGet<EmbeddingModelRow[]>("/embedding-models"), refetchInterval: 30000 });
  const jobs = useQuery({
    queryKey: ["embedding-jobs", offset],
    queryFn: () => apiGet<Page<EmbeddingJobRow>>("/embedding-jobs", { limit: 50, offset }),
    refetchInterval: (q) => (q.state.data?.items.some((j) => ["queued", "running"].includes(j.status)) ? 2000 : 15000),
  });
  return (
    <div className="space-y-5">
      <PageHeader title={t("Embedding jobs")} description="Local BGE-M3 dense embeddings on CPU. No hosted inference API is used." />
      <Card title="Embedding models">
        {models.isPending ? <LoadingBlock /> : models.error ? <ErrorState error={models.error} onRetry={() => models.refetch()} /> : (
          <div className="space-y-3">
            {models.data.map((m) => (
              <div key={m.id} className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4" data-testid="embedding-model">
                <div><div className="text-xs text-muted">Model</div><div className="font-medium">{m.model_name}</div><div className="text-xs text-muted">key {m.key} · {m.provider}</div></div>
                <div><div className="text-xs text-muted">Revision</div><code className="break-all text-xs">{m.revision}</code></div>
                <div><div className="text-xs text-muted">Vectors</div><div>{fmtNumber(m.vectors)} × {m.dimension}d · {m.normalization} · {m.distance_metric}</div><div className="text-xs text-muted">max {m.max_tokens} tokens · pooling {m.pooling}</div></div>
                <div className="flex flex-wrap items-start gap-1">
                  <StatusPill status={m.service.loaded ? "ok" : "error"} label={m.service.loaded ? "service ready" : m.service.reachable ? "loading" : "unreachable"} />
                  <Badge tone={m.service.revision_matches ? "success" : "danger"}>{m.service.revision_matches ? "revision matches" : "revision mismatch"}</Badge>
                  {m.service.device && <Badge>{m.service.device}</Badge>}
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
      <Card title={t("Jobs")}>
        {jobs.isPending ? <LoadingBlock rows={5} /> : jobs.error ? <ErrorState error={jobs.error} onRetry={() => jobs.refetch()} /> : jobs.data.items.length === 0 ? <EmptyState title={t("No data yet")} description="Embedding jobs start when chunks are approved and embedded or published." /> : (
          <>
            <Table>
              <thead><tr><th>{t("Document")}</th><th>{t("Status")}</th><th>Progress</th><th>Chunks</th><th>Reused</th><th>Duration</th><th>Publish</th><th>{t("Created")}</th></tr></thead>
              <tbody>
                {jobs.data.items.map((j) => (
                  <tr key={j.id}>
                    <td className="max-w-xs truncate">{j.document_id ? <Link className="text-primary hover:underline" href={`/chunking-studio?document=${j.document_id}${j.chunk_set_id ? `&set=${j.chunk_set_id}` : ""}`}>{j.document_title ?? j.document_id}</Link> : "—"}</td>
                    <td><StatusPill status={j.status} />{j.error && <div className="max-w-56 truncate text-xs text-danger" title={j.error}>{j.error}</div>}</td>
                    <td className="w-32"><ProgressBar value={j.progress} label="progress" /><div className="text-[11px] text-muted">{j.stage}</div></td>
                    <td className="tabular-nums">{j.embedded_chunks}/{j.total_chunks}</td>
                    <td className="tabular-nums">{j.reused_chunks}</td>
                    <td className="tabular-nums">{fmtMs(j.duration_ms)}</td>
                    <td>{j.publish_on_complete ? "yes" : "no"}</td>
                    <td className="whitespace-nowrap text-xs text-muted">{fmtDate(j.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
            <div className="mt-2 flex justify-end gap-2">
              <Button size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>Previous</Button>
              <Button size="sm" disabled={offset + 50 >= jobs.data.total} onClick={() => setOffset(offset + 50)}>Next</Button>
            </div>
          </>
        )}
      </Card>
    </div>
  );
}
