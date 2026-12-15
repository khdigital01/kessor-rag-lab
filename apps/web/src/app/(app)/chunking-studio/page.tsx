"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheck, Copy, Eye, FileSearch, GitCompare, ListChecks, Play, Plus, RefreshCw, Save, Scissors, Sparkles, X } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { ChunkList } from "@/components/studio/chunk-list";
import { ConfigForm } from "@/components/studio/config-panel";
import { DocumentText } from "@/components/studio/document-text";
import { fromChunk, fromPreview, type ViewChunk } from "@/components/studio/model";
import { ChunkBar, Histogram, StatsTiles } from "@/components/studio/visuals";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, Checkbox, EmptyState, ErrorState, Field, InlineError, Input, LoadingBlock, Modal, PageHeader, ProgressBar, Select, StatusPill, Table } from "@/components/ui";
import { ApiError, apiGet, apiPost, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { DEFAULT_CONFIG, validateConfig } from "@/lib/chunking";
import { fmtBytes, fmtDate, fmtNumber, fmtPct } from "@/lib/format";
import { PROCESSING, useDocuments } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import type { Chunk, ChunkConfig, ChunkSet, DocumentDetail, ExtractedText, Job, PreviewResponse, SavedConfig, Strategy } from "@/lib/types";

type ChunksResponse = { chunk_set: ChunkSet | null; chunks: Chunk[] };
type PublishResponse = { status: "published" | "embedding"; job?: Job; message?: string; published_chunks?: number };

function DocumentPicker() {
  const t = useT();
  const router = useRouter();
  const [q, setQ] = useState("");
  const docs = useDocuments({ q: q || undefined, limit: 100 }, { poll: false });
  return (
    <div className="max-w-3xl">
      <PageHeader title={t("Chunking Studio")} description="Inspect and control how a document becomes searchable chunks." />
      <Card title={t("Select a document")}>
        <label className="sr-only" htmlFor="pick-q">{t("Search")}</label>
        <Input id="pick-q" placeholder={`${t("Search")}…`} value={q} onChange={(e) => setQ(e.target.value)} className="mb-3" />
        {docs.isPending ? <LoadingBlock /> : docs.error ? <ErrorState error={docs.error} /> : docs.data.items.length === 0 ? <EmptyState title={t("No data yet")} /> : (
          <ul className="divide-y divide-border">
            {docs.data.items.map((d) => (
              <li key={d.id}>
                <button type="button" className="flex w-full items-center gap-3 py-2 text-left text-sm hover:bg-subtle" onClick={() => router.push(`/chunking-studio?document=${d.id}`)} data-testid="pick-document">
                  <span className="min-w-0 flex-1 truncate font-medium">{d.title}</span>
                  <StatusPill status={d.status} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

function CompareModal({ result, onClose }: { result: PreviewResponse; onClose: () => void }) {
  const rows: [string, (i: number) => string][] = [
    ["Strategy", (i) => result.previews[i].config.strategy],
    ["Size / overlap", (i) => `${result.previews[i].config.chunk_size} / ${result.previews[i].config.chunk_overlap}`],
    ["Total chunks", (i) => fmtNumber(result.previews[i].stats.total_chunks)],
    ["Avg tokens", (i) => fmtNumber(result.previews[i].stats.avg_tokens, 1)],
    ["Min / max tokens", (i) => `${result.previews[i].stats.min_tokens} / ${result.previews[i].stats.max_tokens}`],
    ["Overlap", (i) => fmtPct(result.previews[i].stats.overlap_pct)],
    ["Chunk tokens (with overlap)", (i) => fmtNumber(result.previews[i].stats.total_chunk_tokens)],
    ["Vector storage (est., float32)", (i) => (result.previews[i].stats.vector_bytes_estimate !== undefined ? fmtBytes(result.previews[i].stats.vector_bytes_estimate as number) : "—")],
    ["Coverage", (i) => fmtPct(result.previews[i].stats.coverage_pct)],
    ["Duplicates", (i) => fmtNumber(result.previews[i].stats.duplicate_chunks)],
    ["Below minimum", (i) => fmtNumber(result.previews[i].stats.below_min_chunks)],
    ["Over size", (i) => fmtNumber(result.previews[i].stats.over_size_chunks)],
    ["Warnings", (i) => (result.previews[i].warnings.join("; ") || "—")],
  ];
  return (
    <Modal open wide title="Configuration comparison (preview only, nothing saved)" onClose={onClose} testId="compare-dialog">
      <Table>
        <thead><tr><th>Metric</th>{result.previews.map((_, i) => <th key={i}>Config {i + 1}</th>)}</tr></thead>
        <tbody>
          {rows.map(([label, f]) => (
            <tr key={label}><td className="font-medium">{label}</td>{result.previews.map((_, i) => <td key={i} className="tabular-nums">{f(i)}</td>)}</tr>
          ))}
        </tbody>
      </Table>
    </Modal>
  );
}

function Studio({ docId, setParam, chunkParam }: { docId: string; setParam: string | null; chunkParam: string | null }) {
  const t = useT();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const { can } = useAuth();

  const doc = useQuery({
    queryKey: ["document", docId],
    queryFn: () => apiGet<DocumentDetail>(`/documents/${docId}`),
    refetchInterval: (s) => (s.state.data && PROCESSING.has(s.state.data.status) ? 2500 : false),
  });
  const sets = useQuery({ queryKey: ["chunk-sets", docId], queryFn: () => apiGet<ChunkSet[]>(`/documents/${docId}/chunk-sets`) });
  const chunksQ = useQuery({
    queryKey: ["chunks", docId, setParam ?? "default"],
    queryFn: () => apiGet<ChunksResponse>(`/documents/${docId}/chunks`, { chunk_set_id: setParam ?? undefined }),
    refetchInterval: (s) => (!s.state.data?.chunk_set && doc.data && PROCESSING.has(doc.data.status) ? 3000 : false),
  });
  const set = chunksQ.data?.chunk_set ?? null;
  const versionId = set?.document_version_id ?? doc.data?.latest_version_id ?? undefined;
  const extracted = useQuery({
    queryKey: ["extracted", docId, versionId],
    queryFn: () => apiGet<ExtractedText>(`/documents/${docId}/extracted-text`, { version_id: versionId }),
    enabled: !!versionId && !!doc.data && !["uploaded", "scanning", "extracting", "quarantined"].includes(doc.data.status),
    retry: false,
  });
  const strategies = useQuery({ queryKey: ["strategies"], queryFn: () => apiGet<{ strategies: Strategy[]; default_config: ChunkConfig }>("/chunking/strategies"), staleTime: Infinity });
  const saved = useQuery({ queryKey: ["chunk-configs"], queryFn: () => apiGet<SavedConfig[]>("/chunking/configurations") });

  const [config, setConfig] = useState<ChunkConfig>(DEFAULT_CONFIG);
  const initFor = useRef<string | null>(null);
  useEffect(() => {
    if (set && initFor.current !== set.id) {
      initFor.current = set.id;
      setConfig({ ...DEFAULT_CONFIG, ...set.config });
    }
  }, [set]);
  const [mode, setMode] = useState<"saved" | "preview">("saved");
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [selected, setSelected] = useState<string | null>(chunkParam);
  const [compareList, setCompareList] = useState<ChunkConfig[]>([]);
  const [compareResult, setCompareResult] = useState<PreviewResponse | null>(null);
  const [saveOpen, setSaveOpen] = useState(false);
  const [cfgName, setCfgName] = useState("");
  const [cfgDefault, setCfgDefault] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [showPdf, setShowPdf] = useState(false);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["chunks", docId] });
    qc.invalidateQueries({ queryKey: ["chunk-sets", docId] });
    qc.invalidateQueries({ queryKey: ["document", docId] });
  };
  const job = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => apiGet<Job>(`/jobs/${jobId}`),
    enabled: !!jobId,
    refetchInterval: (s) => (s.state.data && !["queued", "running"].includes(s.state.data.status) ? false : 2000),
  });
  useEffect(() => {
    const j = job.data;
    if (!j || ["queued", "running"].includes(j.status)) return;
    refresh();
    if (j.status === "succeeded") toast("success", (j.result as { publish?: unknown }).publish ? "Embeddings generated and the searchable version was published." : "Embedding job finished.");
    else toast("error", `Job ${j.status}: ${j.error_message ?? j.error_code ?? ""}`);
    setJobId(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.data?.status]);

  const goSet = (id: string) => {
    setMode("saved");
    setSelected(null);
    router.replace(`/chunking-studio?document=${docId}&set=${id}`);
  };

  const wrap = <T,>(fn: () => Promise<T>, onOk?: (r: T) => void) =>
    useMutation({ mutationFn: fn, onSuccess: (r: T) => { setError(null); onOk?.(r); }, onError: (e) => setError(e) });

  const previewM = wrap(
    () => apiPost<PreviewResponse>(`/documents/${docId}/chunk-preview`, { config, version_id: versionId, include_chunks: true, max_chunks: 3000 }),
    (r) => { setPreview(r); setMode("preview"); setSelected(null); },
  );
  const compareM = wrap(
    () => apiPost<PreviewResponse>(`/documents/${docId}/chunk-preview`, { configs: compareList.length ? compareList : [config], version_id: versionId, include_chunks: false }),
    (r) => setCompareResult(r),
  );
  const regenerateM = wrap(() => apiPost<ChunkSet>(`/documents/${docId}/chunk`, { config, version_id: versionId }), (s) => { toast("success", `Draft chunk set created (${s.counts.total} chunks)`); refresh(); goSet(s.id); });
  const saveCfgM = wrap(
    () => apiPost<SavedConfig>("/chunking/configurations", { name: cfgName, config, is_default: cfgDefault, kb_id: null }),
    () => { qc.invalidateQueries({ queryKey: ["chunk-configs"] }); setSaveOpen(false); setCfgName(""); toast("success", t("Saved")); },
  );
  const approveAllM = wrap(() => apiPost<{ approved: number }>(`/chunk-sets/${set?.id}/approve-all`), (r) => { toast("success", `${r.approved} chunks approved`); refresh(); });
  const embedM = wrap(() => apiPost<Job>(`/documents/${docId}/embed`, {}, { chunk_set_id: set?.id }), (j) => { setJobId(j.id); toast("info", "Embedding job queued"); refresh(); });
  const publishM = wrap(() => apiPost<PublishResponse>(`/chunk-sets/${set?.id}/publish`, { embed_if_needed: true }), (r) => {
    if (r.status === "embedding" && r.job) { setJobId(r.job.id); toast("info", r.message ?? "Embedding before publishing…"); }
    else toast("success", `Published: ${r.published_chunks} chunks are searchable.`);
    refresh();
  });
  const cloneM = wrap(() => apiPost<ChunkSet>(`/chunk-sets/${set?.id}/clone`), (s) => { toast("success", "Draft created from this chunk set"); refresh(); goSet(s.id); });

  const strategy = config.strategy;
  const view: ViewChunk[] = useMemo(() => {
    if (mode === "preview" && preview) return (preview.previews[0].chunks ?? []).map((c) => fromPreview(c, preview.previews[0].config.strategy));
    return (chunksQ.data?.chunks ?? []).map(fromChunk);
  }, [mode, preview, chunksQ.data]);
  const sel = view.find((c) => c.key === selected) ?? null;
  const highlight: [number, number] | null = sel && sel.start !== null && sel.end !== null ? [sel.start, sel.end] : null;
  const stats = mode === "preview" && preview ? preview.previews[0].stats : set?.stats;
  const counts = mode === "preview" ? null : set?.counts;
  const configErrors = validateConfig(config);
  const busyJob = !!jobId;

  if (doc.isPending) return <LoadingBlock rows={8} />;
  if (doc.error) return <ErrorState error={doc.error} onRetry={() => doc.refetch()} />;
  const d = doc.data;
  const isPdf = d.mime_type === "application/pdf";
  const setEditable = set && (set.status === "draft" || set.status === "published");

  return (
    <div className="space-y-4" data-testid="chunking-studio">
      <PageHeader
        title={<span className="flex items-center gap-2"><Scissors className="size-5 text-primary" aria-hidden />{t("Chunking Studio")}</span>}
        description={<span className="flex flex-wrap items-center gap-2"><Link href={`/documents/${d.id}`} className="font-medium text-primary hover:underline">{d.title}</Link><StatusPill status={d.status} testId="studio-doc-status" />{d.kb_name && <span>· {d.kb_name}</span>}</span>}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="set-select" className="text-sm text-muted">{t("Chunk set")}</label>
            <Select id="set-select" data-testid="set-select" className="w-72" value={set?.id ?? ""} onChange={(e) => goSet(e.target.value)}>
              {!set && <option value="">—</option>}
              {(sets.data ?? []).map((s) => <option key={s.id} value={s.id}>{t(s.status)} · {s.strategy} {s.config?.chunk_size}/{s.config?.chunk_overlap} · {fmtDate(s.created_at)}</option>)}
            </Select>
            {set && set.status !== "draft" && can("chunk.edit") && <Button icon={<Copy className="size-4" />} loading={cloneM.isPending} onClick={() => cloneM.mutate()}>{t("Create draft from this set")}</Button>}
          </div>
        }
      />

      {PROCESSING.has(d.status) && !set && (
        <Card><div className="space-y-2" aria-live="polite"><p className="text-sm">The document is being processed ({t(d.status)}). Chunks appear when extraction finishes.</p><ProgressBar value={d.progress} label="processing" /></div></Card>
      )}
      {set?.status === "published" && mode === "saved" && <p className="rounded-md bg-success/10 px-3 py-2 text-sm text-success">This is the searchable version. Edits create new revisions; the previous text stays searchable until the new revision is approved and embedded. Split and merge need a draft.</p>}
      {set && ["superseded", "discarded"].includes(set.status) && <p className="rounded-md bg-subtle px-3 py-2 text-sm">This chunk set is {set.status} and read-only. Create a draft from it to work on it again.</p>}
      {mode === "preview" && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm" data-testid="preview-banner" role="status">
          <Eye className="size-4 text-warning" aria-hidden />
          <strong>{t("Preview (not saved)")}</strong>
          <span className="text-muted">{preview?.note}</span>
          <Button size="sm" className="ml-auto" icon={<X className="size-3.5" />} onClick={() => { setMode("saved"); setSelected(null); }}>{t("Back to saved chunks")}</Button>
        </div>
      )}
      {error ? <InlineError error={error} /> : null}

      <div className="grid gap-4 xl:grid-cols-12">
        {/* Left: original document */}
        <Card title={t("Original document")} className="xl:col-span-4" bodyClassName="p-3" testId="panel-original"
          actions={isPdf && <Button size="sm" variant="ghost" onClick={() => setShowPdf((v) => !v)}>{showPdf ? t("Extracted text") : "PDF"}</Button>}>
          {showPdf && isPdf ? (
            <iframe title="Original PDF" src={`/api/v1/documents/${d.id}/original${sel?.page ? `#page=${sel.page}` : ""}`} className="h-[72vh] w-full rounded border border-border bg-white" />
          ) : extracted.isPending ? (extracted.fetchStatus === "idle" ? <p className="text-sm text-muted">Waiting for extraction…</p> : <LoadingBlock rows={8} />) : extracted.error ? (
            extracted.error instanceof ApiError && extracted.error.code === "not_extracted" ? <EmptyState title="Not extracted yet" /> : <ErrorState error={extracted.error} onRetry={() => extracted.refetch()} />
          ) : (
            <DocumentText data={extracted.data} highlight={highlight} maxHeight="64vh" />
          )}
        </Card>

        {/* Center: chunks */}
        <section className="space-y-3 xl:col-span-5" aria-label={t("Generated chunks")} data-testid="panel-chunks">
          {stats && (
            <Card bodyClassName="space-y-3 p-3">
              <ChunkBar chunks={view} total={extracted.data?.text.length ?? stats.original_chars ?? 1} selected={selected} onSelect={setSelected} />
              <Histogram stats={stats} />
              <StatsTiles stats={stats} counts={counts} />
            </Card>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold">{mode === "preview" ? t("Preview (not saved)") : t("Generated chunks")} <span className="text-sm font-normal text-muted">({view.filter((c) => c.role !== "parent").length})</span></h2>
            {mode === "saved" && set && counts && <span className="text-xs text-muted">{counts.approved} approved · {counts.pending + counts.edited} to review · {counts.excluded} excluded</span>}
          </div>
          {chunksQ.isPending && mode === "saved" ? <LoadingBlock rows={6} /> : chunksQ.error ? <ErrorState error={chunksQ.error} onRetry={() => chunksQ.refetch()} /> : view.length === 0 ? (
            <EmptyState icon={<FileSearch className="size-8" />} title="No chunks yet" description="Preview chunks or regenerate a draft with the configuration on the right." />
          ) : (
            <div className="max-h-[70vh] overflow-auto pr-1">
              <ChunkList chunks={view} selected={selected} onSelect={setSelected} chunkSet={set} preview={mode === "preview"} onChanged={refresh} onError={(e) => { setError(e); toast("error", errorMessage(e)); }} />
            </div>
          )}
        </section>

        {/* Right: configuration and actions */}
        <section className="space-y-4 xl:col-span-3" data-testid="panel-config">
          <Card title={t("Chunk configuration")} bodyClassName="p-3">
            {strategies.data ? (
              <ConfigForm config={config} onChange={setConfig} strategies={strategies.data.strategies} saved={saved.data ?? []}
                onLoadSaved={(c) => setConfig({ ...DEFAULT_CONFIG, ...c.params, strategy: c.strategy })} />
            ) : <LoadingBlock />}
            <div className="mt-4 grid gap-2">
              {can("chunk.preview") && <Button variant="primary" icon={<Play className="size-4" />} data-testid="preview-chunks" disabled={configErrors.length > 0 || !versionId} loading={previewM.isPending} onClick={() => previewM.mutate()}>{t("Preview chunks")}</Button>}
              {can("chunk.preview") && (
                <div className="flex gap-2">
                  <Button className="flex-1" size="sm" icon={<Plus className="size-3.5" />} disabled={configErrors.length > 0 || compareList.length >= 4} onClick={() => setCompareList((l) => [...l, { ...config }])}>{t("Add to comparison")} ({compareList.length}/4)</Button>
                  <Button className="flex-1" size="sm" icon={<GitCompare className="size-3.5" />} disabled={!versionId} loading={compareM.isPending} onClick={() => compareM.mutate()} data-testid="compare-configs">{t("Compare configurations")}</Button>
                </div>
              )}
              {compareList.length > 0 && (
                <ul className="space-y-1 text-xs">
                  {compareList.map((c, i) => (
                    <li key={i} className="flex items-center gap-1"><Badge>{i + 1}</Badge>{c.strategy} {c.chunk_size}/{c.chunk_overlap}<button type="button" className="ml-auto rounded p-0.5 hover:bg-subtle" aria-label={`Remove configuration ${i + 1}`} onClick={() => setCompareList((l) => l.filter((_, j) => j !== i))}><X className="size-3" /></button></li>
                  ))}
                </ul>
              )}
              {can("chunk.preview") && can("chunk.edit") && <Button icon={<RefreshCw className="size-4" />} data-testid="regenerate" disabled={configErrors.length > 0 || !versionId} loading={regenerateM.isPending} onClick={() => regenerateM.mutate()}>{t("Regenerate draft chunks")}</Button>}
              {can("chunk.edit") && <Button icon={<Save className="size-4" />} disabled={configErrors.length > 0} onClick={() => setSaveOpen(true)}>{t("Save configuration")}</Button>}
            </div>
            <p className="mt-2 text-[11px] text-muted">Previews and comparisons never change the searchable version. Regenerating replaces only the current draft.</p>
          </Card>

          {set && mode === "saved" && (
            <Card title="Review and publish" bodyClassName="p-3">
              <div className="grid gap-2">
                {can("chunk.approve") && setEditable && <Button icon={<ListChecks className="size-4" />} data-testid="approve-all" loading={approveAllM.isPending} disabled={!counts || counts.pending + counts.edited === 0} onClick={() => approveAllM.mutate()}>{t("Approve all")}</Button>}
                {can("embedding.generate") && setEditable && <Button icon={<Sparkles className="size-4" />} data-testid="generate-embeddings" loading={embedM.isPending} disabled={busyJob || !counts?.approved} onClick={() => embedM.mutate()}>{t("Generate embeddings")}</Button>}
                {can("chunk.approve") && set.status === "draft" && <Button variant="success" icon={<CircleCheck className="size-4" />} data-testid="publish" loading={publishM.isPending} disabled={busyJob} onClick={() => publishM.mutate()}>{t("Publish searchable version")}</Button>}
              </div>
              {counts && <div className="mt-3 space-y-1 text-xs"><div className="flex justify-between"><span>{t("Embedding coverage")}</span><span>{fmtPct(counts.embedding_coverage_pct)}</span></div><ProgressBar value={counts.embedding_coverage_pct} label="embedding coverage" /></div>}
              {jobId && (
                <div className="mt-3 space-y-1 text-xs" aria-live="polite" data-testid="job-progress">
                  <div className="flex justify-between"><span>{job.data?.stage ?? "queued"}</span><span>{job.data?.progress ?? 0}%</span></div>
                  <ProgressBar value={job.data?.progress ?? 0} label="job progress" />
                </div>
              )}
              <p className="mt-2 text-[11px] text-muted">Publishing requires every chunk to be approved or excluded. Missing embeddings are generated first with the local BGE-M3 model.</p>
            </Card>
          )}
          {set && (
            <Card title="Chunk set" bodyClassName="p-3 text-xs">
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
                <dt className="text-muted">{t("Status")}</dt><dd><StatusPill status={set.status} testId="set-status" /></dd>
                <dt className="text-muted">{t("Strategy")}</dt><dd>{set.strategy}</dd>
                <dt className="text-muted">Size / overlap</dt><dd>{set.config.chunk_size} / {set.config.chunk_overlap}</dd>
                <dt className="text-muted">Configuration</dt><dd>{set.configuration_name ?? "custom"}</dd>
                <dt className="text-muted">{t("Created")}</dt><dd>{fmtDate(set.created_at)}</dd>
                <dt className="text-muted">Published</dt><dd>{fmtDate(set.published_at)}</dd>
              </dl>
              {set.stats.warnings && set.stats.warnings.length > 0 && <ul className="mt-2 list-disc pl-4 text-warning">{set.stats.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>}
            </Card>
          )}
        </section>
      </div>

      {compareResult && <CompareModal result={compareResult} onClose={() => setCompareResult(null)} />}
      <Modal open={saveOpen} title={t("Save configuration")} onClose={() => setSaveOpen(false)}
        footer={<><Button onClick={() => setSaveOpen(false)}>{t("Cancel")}</Button><Button variant="primary" loading={saveCfgM.isPending} disabled={cfgName.trim().length < 2} onClick={() => saveCfgM.mutate()}>{t("Save")}</Button></>}>
        <div className="space-y-3">
          <Field label={t("Name")} htmlFor="cfg-name"><Input id="cfg-name" value={cfgName} onChange={(e) => setCfgName(e.target.value)} maxLength={120} /></Field>
          <p className="text-xs text-muted">{strategy} · {config.chunk_size} tokens · {config.chunk_overlap} overlap</p>
          {can("knowledge.update") && <Checkbox label="Organization default for new documents" checked={cfgDefault} onChange={setCfgDefault} />}
          <InlineError error={saveCfgM.error} />
        </div>
      </Modal>
    </div>
  );
}

function StudioInner() {
  const params = useSearchParams();
  const docId = params.get("document");
  if (!docId) return <DocumentPicker />;
  return <Studio key={docId} docId={docId} setParam={params.get("set")} chunkParam={params.get("chunk")} />;
}

export default function ChunkingStudioPage() {
  return (
    <Suspense fallback={<LoadingBlock rows={6} />}>
      <StudioInner />
    </Suspense>
  );
}
