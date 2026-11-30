"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChartColumn, Play } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, Checkbox, EmptyState, ErrorState, Field, InlineError, Input, KV, LoadingBlock, PageHeader, Table } from "@/components/ui";
import { apiGet, apiPost } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, fmtMetric, fmtMs, fmtPct } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { EvalDataset, EvalMetrics, EvalRun, Method } from "@/lib/types";

type RunResponse = { dataset_id: string; index_coverage: Record<string, number>; runs: EvalRun[]; note: string };

function MetricsRow({ label, m }: { label: string; m: EvalMetrics }) {
  return (
    <tr>
      <td className="font-medium">{label}</td>
      <td className="tabular-nums">{m.queries ?? "—"}</td>
      <td className="tabular-nums">{fmtMetric(m.precision_at_k)}</td>
      <td className="tabular-nums">{fmtMetric(m.recall_at_k)}</td>
      <td className="tabular-nums">{fmtMetric(m.mrr)}</td>
      <td className="tabular-nums">{fmtMetric(m.ndcg_at_k)}</td>
      <td className="tabular-nums">{fmtMs(m.latency_ms_mean)}</td>
      <td className="tabular-nums">{fmtMs(m.latency_ms_p95)}</td>
    </tr>
  );
}

function MetricsHead() {
  return <thead><tr><th /><th>Queries</th><th>Precision@k</th><th>Recall@k</th><th>MRR</th><th>nDCG@k</th><th>Latency mean</th><th>Latency p95</th></tr></thead>;
}

function Dataset({ id }: { id: string }) {
  const t = useT();
  const qc = useQueryClient();
  const { can } = useAuth();
  const ds = useQuery({ queryKey: ["evaluation", id], queryFn: () => apiGet<EvalDataset>(`/evaluations/${id}`) });
  const [methods, setMethods] = useState<Method[]>(["vector", "keyword", "hybrid"]);
  const [k, setK] = useState(5);
  const [result, setResult] = useState<RunResponse | null>(null);
  const [openQuery, setOpenQuery] = useState<string | null>(null);
  const run = useMutation({
    mutationFn: () => apiPost<RunResponse>(`/evaluations/${id}/run`, { methods, k }),
    onSuccess: (r) => { setResult(r); qc.invalidateQueries({ queryKey: ["evaluation", id] }); qc.invalidateQueries({ queryKey: ["evaluations"] }); },
  });
  if (ds.isPending) return <LoadingBlock rows={5} />;
  if (ds.error) return <ErrorState error={ds.error} onRetry={() => ds.refetch()} />;
  const d = ds.data;
  return (
    <div className="space-y-4">
      <Card title={<span className="flex items-center gap-2">{d.name}{d.is_synthetic && <Badge tone="warning">synthetic data</Badge>}</span>}>
        {d.description && <p className="mb-3 text-sm text-muted">{d.description}</p>}
        {can("evaluation.manage") && (
          <form className="flex flex-wrap items-end gap-4" onSubmit={(e) => { e.preventDefault(); run.mutate(); }}>
            <fieldset><legend className="mb-1 text-sm font-medium">{t("Method")}</legend>
              <div className="flex gap-3">{(["vector", "keyword", "hybrid"] as Method[]).map((m) => <Checkbox key={m} label={m} checked={methods.includes(m)} onChange={(v) => setMethods((l) => (v ? [...l, m] : l.filter((x) => x !== m)))} />)}</div>
            </fieldset>
            <div className="w-24"><Field label="k" htmlFor="ev-k"><Input id="ev-k" type="number" min={1} max={50} value={k} onChange={(e) => setK(Math.max(1, Math.min(50, Number(e.target.value) || 1)))} /></Field></div>
            <Button type="submit" variant="primary" icon={<Play className="size-4" />} loading={run.isPending} disabled={!methods.length} data-testid="run-evaluation">{t("Run evaluation")}</Button>
          </form>
        )}
        {run.isPending && <p className="mt-2 text-xs text-muted" aria-live="polite">Running {d.query_count} queries × {methods.length} methods with the local embedding model…</p>}
        <div className="mt-2"><InlineError error={run.error} /></div>
      </Card>

      {result && (
        <Card title={`Results (k=${result.runs[0]?.k})`} testId="evaluation-results">
          <p className="mb-3 rounded-md bg-subtle px-3 py-2 text-xs">{result.note}</p>
          <Table><MetricsHead /><tbody>{result.runs.map((r) => <MetricsRow key={r.id} label={r.method} m={r.metrics} />)}</tbody></Table>
          <h3 className="mb-2 mt-5 text-sm font-semibold">By language</h3>
          <Table>
            <MetricsHead />
            <tbody>
              {result.runs.flatMap((r) => Object.entries(r.metrics.by_language ?? {}).map(([lang, m]) => <MetricsRow key={`${r.id}-${lang}`} label={`${r.method} · ${lang}`} m={m} />))}
            </tbody>
          </Table>
          <h3 className="mb-2 mt-5 text-sm font-semibold">Index coverage</h3>
          <KV items={Object.entries(result.index_coverage).map(([key, v]) => [key.replaceAll("_", " "), key.endsWith("pct") ? fmtPct(v) : String(v)] as [string, string])} />
          <h3 className="mb-2 mt-5 text-sm font-semibold">Per query</h3>
          <Table>
            <thead><tr><th>Query</th><th>Lang</th>{result.runs.map((r) => <th key={r.id}>{r.method} RR / P@k</th>)}</tr></thead>
            <tbody>
              {(result.runs[0]?.per_query ?? []).map((q, i) => (
                <tr key={q.query_id}>
                  <td className="max-w-md">
                    <button type="button" className="text-left hover:underline" onClick={() => setOpenQuery(openQuery === q.query_id ? null : q.query_id)} aria-expanded={openQuery === q.query_id}>{q.query}</button>
                    {openQuery === q.query_id && (
                      <div className="mt-1 space-y-1 text-xs text-muted">
                        {result.runs.map((r) => <div key={r.id}><strong>{r.method}</strong>: {(r.per_query?.[i]?.top_results ?? []).map((x) => `#${x.rank} ${x.document_title} › ${x.heading}`).join(" | ") || "no results"}</div>)}
                      </div>
                    )}
                  </td>
                  <td className="text-xs">{q.language}</td>
                  {result.runs.map((r) => { const pq = r.per_query?.[i]; return <td key={r.id} className="tabular-nums">{pq ? `${fmtMetric(pq.reciprocal_rank)} / ${fmtMetric(pq.precision_at_k)}` : "—"}</td>; })}
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      )}

      <Card title={`${t("Queries")} (${d.query_count})`}>
        <Table>
          <thead><tr><th>Query</th><th>Lang</th><th>Category</th><th>Judgments</th></tr></thead>
          <tbody>
            {(d.queries ?? []).map((q) => (
              <tr key={q.id}><td>{q.query_text}</td><td className="text-xs">{q.language}</td><td className="text-xs">{q.category}</td>
                <td className="text-xs">{q.judgments.map((j, i) => <span key={i} className="mr-1 inline-block"><Badge>{j.target_type}{j.section_match ? `: ${j.section_match}` : ""} · g{j.grade}</Badge></span>)}</td></tr>
            ))}
          </tbody>
        </Table>
      </Card>

      {(d.runs ?? []).length > 0 && (
        <Card title="Run history">
          <Table><thead><tr><th>Method</th><th>k</th><th>Precision@k</th><th>Recall@k</th><th>MRR</th><th>nDCG@k</th><th>When</th></tr></thead>
            <tbody>{(d.runs ?? []).map((r) => <tr key={r.id}><td>{r.method}</td><td>{r.k}</td><td>{fmtMetric(r.metrics.precision_at_k)}</td><td>{fmtMetric(r.metrics.recall_at_k)}</td><td>{fmtMetric(r.metrics.mrr)}</td><td>{fmtMetric(r.metrics.ndcg_at_k)}</td><td className="text-xs text-muted">{fmtDate(r.started_at)}</td></tr>)}</tbody>
          </Table>
        </Card>
      )}
    </div>
  );
}

export default function EvaluationPage() {
  const t = useT();
  const list = useQuery({ queryKey: ["evaluations"], queryFn: () => apiGet<EvalDataset[]>("/evaluations") });
  const [selected, setSelected] = useState<string | null>(null);
  const current = selected ?? list.data?.[0]?.id ?? null;
  return (
    <div>
      <PageHeader title={t("Evaluation")} description="Retrieval quality without an LLM: Precision@k, Recall@k, MRR and nDCG over judged queries. Metrics describe the dataset they were measured on." />
      <div className="grid gap-4 lg:grid-cols-12">
        <Card title={t("Datasets")} className="lg:col-span-3" bodyClassName="p-2">
          {list.isPending ? <LoadingBlock /> : list.error ? <ErrorState error={list.error} /> : list.data.length === 0 ? <EmptyState icon={<ChartColumn className="size-6" />} title={t("No data yet")} description="Save test queries from the Search Lab, or run make seed for the synthetic set." /> : (
            <ul className="space-y-1">
              {list.data.map((d) => (
                <li key={d.id}>
                  <button type="button" onClick={() => setSelected(d.id)} className={`w-full rounded-md px-2 py-2 text-left text-sm ${current === d.id ? "bg-primary/10 text-primary" : "hover:bg-subtle"}`}>
                    <div className="font-medium">{d.name}</div>
                    <div className="text-xs text-muted">{d.query_count} queries{d.is_synthetic ? " · synthetic" : ""}{d.recent_runs[0] ? ` · last MRR ${fmtMetric(d.recent_runs[0].metrics.mrr)}` : ""}</div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <div className="lg:col-span-9">{current ? <Dataset key={current} id={current} /> : null}</div>
      </div>
    </div>
  );
}
