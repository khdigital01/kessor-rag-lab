"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, Layers, GitCompare, Save, Search as SearchIcon, Info } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ResultCard } from "@/components/search/result-card";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, Checkbox, EmptyState, Field, InlineError, Input, Modal, PageHeader, Select, StatusPill, Table, Tabs, Textarea } from "@/components/ui";
import { apiGet, apiPost } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, fmtMs } from "@/lib/format";
import { useDocuments, useKnowledgeBases } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import type { ChunkSet, CompareResponse, ContextPackage, EvalDataset, Method, SearchConfig, SearchResponse } from "@/lib/types";
import { CLASSIFICATIONS } from "@/lib/types";

const METHODS: Method[] = ["vector", "keyword", "hybrid"];
type Tab = "results" | "compare" | "variants" | "context";
const methodLabel = (m: string) => (m === "vector" || m === "semantic" ? "Semantic" : m === "keyword" ? "Keyword" : "Hybrid");

function Timings({ timings }: { timings: Record<string, number> }) {
  const parts: [string, string][] = [["query_embedding_ms", "query embedding"], ["vector_ms", "semantic"], ["keyword_ms", "keyword"], ["fusion_ms", "RRF fusion"], ["total_ms", "total"]];
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted" data-testid="timings">
      {parts.filter(([k]) => timings[k] !== undefined).map(([k, label]) => (
        <span key={k} className={k === "total_ms" ? "font-medium text-fg" : ""}>{label}: {fmtMs(timings[k])}</span>
      ))}
    </div>
  );
}

function RunHeader({ run }: { run: SearchResponse }) {
  const t = useT();
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge tone="primary">{t(methodLabel(run.method))}</Badge>
        {run.label && run.label !== run.method && <Badge>{run.label}</Badge>}
        <span className="text-muted">{run.results.length} {t("Results").toLowerCase()} · query language: {run.query_language}</span>
        {run.scope === "experiment" && <Badge tone="warning">experiment scope</Badge>}
        {run.embedding_model && <span className="text-xs text-muted">model {run.embedding_model.name ?? run.embedding_model.key} @ {run.embedding_model.revision.slice(0, 12)}</span>}
      </div>
      <Timings timings={run.timings} />
      {run.retrievers && (
        <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-muted" data-testid="retrievers">
          <span>semantic: {run.retrievers.semantic.executed ? `ran, ${run.retrievers.semantic.candidates} candidates` : "not run"}</span>
          <span>keyword: {run.retrievers.keyword.executed ? `ran, ${run.retrievers.keyword.candidates} candidates` : "not run"}</span>
          {run.retrievers.fusion && <span>fusion: RRF k={String(run.params.rrf_k ?? "")}</span>}
        </div>
      )}
      {(run.query_identifiers?.length ?? 0) > 0 && (
        <div className="flex flex-wrap items-center gap-1 text-[11px]" data-testid="query-identifiers">
          <span className="text-muted">exact identifiers in the query:</span>
          {run.query_identifiers!.map((i) => <Badge key={`${i.kind}:${i.value}`} title={i.kind}><code>{i.value}</code> <span className="text-muted">{i.kind}</span></Badge>)}
        </div>
      )}
    </div>
  );
}

function SaveQueryModal({ runId, onClose }: { runId: string; onClose: () => void }) {
  const t = useT();
  const toast = useToast();
  const ds = useQuery({ queryKey: ["evaluations"], queryFn: () => apiGet<EvalDataset[]>("/evaluations") });
  const [datasetId, setDatasetId] = useState("");
  const [name, setName] = useState("");
  const [category, setCategory] = useState("");
  const [judgeBy, setJudgeBy] = useState<"section" | "chunk" | "document">("section");
  const m = useMutation({
    mutationFn: () => apiPost<{ dataset_id: string; judgments: number }>(`/search/runs/${runId}/save-query`, { dataset_id: datasetId || null, dataset_name: datasetId ? null : name, category: category || null, judge_by: judgeBy }),
    onSuccess: (r) => { toast("success", `Saved with ${r.judgments} judgments`); onClose(); },
  });
  return (
    <Modal open title={t("Save test query")} onClose={onClose} footer={<><Button onClick={onClose}>{t("Cancel")}</Button><Button variant="primary" loading={m.isPending} disabled={!datasetId && name.trim().length < 2} onClick={() => m.mutate()}>{t("Save")}</Button></>}>
      <div className="space-y-3">
        <p className="text-xs text-muted">Results you marked relevant or irrelevant become relevance judgments for this query.</p>
        <Field label="Dataset" htmlFor="sq-ds">
          <Select id="sq-ds" value={datasetId} onChange={(e) => setDatasetId(e.target.value)}>
            <option value="">New dataset…</option>
            {(ds.data ?? []).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
          </Select>
        </Field>
        {!datasetId && <Field label="New dataset name" htmlFor="sq-name"><Input id="sq-name" value={name} onChange={(e) => setName(e.target.value)} /></Field>}
        <Field label="Category" htmlFor="sq-cat"><Input id="sq-cat" value={category} onChange={(e) => setCategory(e.target.value)} placeholder="e.g. ssh" /></Field>
        <Field label="Judge by" htmlFor="sq-judge" hint="Section judgments survive re-chunking; chunk judgments do not.">
          <Select id="sq-judge" value={judgeBy} onChange={(e) => setJudgeBy(e.target.value as typeof judgeBy)}>
            <option value="section">Section (heading)</option>
            <option value="chunk">Chunk</option>
            <option value="document">Document</option>
          </Select>
        </Field>
        <InlineError error={m.error} />
      </div>
    </Modal>
  );
}

export default function SearchLabPage() {
  const t = useT();
  const toast = useToast();
  const { can } = useAuth();
  const kbs = useKnowledgeBases();
  const [query, setQuery] = useState("");
  const [method, setMethod] = useState<Method>("hybrid");
  const [topK, setTopK] = useState(20);
  const [minSim, setMinSim] = useState("");
  const [kbIds, setKbIds] = useState<string[]>([]);
  const [docId, setDocId] = useState("");
  const [language, setLanguage] = useState("");
  const [classes, setClasses] = useState<string[]>([]);
  const [sourceType, setSourceType] = useState("");
  const [vecCand, setVecCand] = useState(30);
  const [kwCand, setKwCand] = useState(30);
  const [rrfK, setRrfK] = useState(60);
  const [includeParent, setIncludeParent] = useState(false);
  const [budget, setBudget] = useState(3000);
  const [tab, setTab] = useState<Tab>("results");
  const [run, setRun] = useState<SearchResponse | null>(null);
  const [compare, setCompare] = useState<CompareResponse | null>(null);
  const [variants, setVariants] = useState<CompareResponse | null>(null);
  const [context, setContext] = useState<ContextPackage | null>(null);
  const [saveOpen, setSaveOpen] = useState(false);
  const [varDoc, setVarDoc] = useState("");
  const [varSets, setVarSets] = useState<string[]>([]);
  const [error, setError] = useState<unknown>(null);
  const cfg = useQuery({ queryKey: ["search-config"], queryFn: () => apiGet<SearchConfig>("/search/config"), staleTime: Infinity });
  useEffect(() => {
    if (!cfg.data) return;
    setTopK(cfg.data.hybrid_top_k);
    setVecCand(cfg.data.semantic_top_k);
    setKwCand(cfg.data.keyword_top_k);
    setRrfK(cfg.data.rrf_k);
  }, [cfg.data]);

  const docs = useDocuments({ kb_id: kbIds.length === 1 ? kbIds[0] : undefined, status: "indexed", limit: 200 }, { poll: false });
  const allDocs = useDocuments({ kb_id: kbIds.length === 1 ? kbIds[0] : undefined, limit: 200 }, { poll: false, enabled: tab === "variants" });
  const varSetsQ = useQuery({ queryKey: ["chunk-sets", varDoc], queryFn: () => apiGet<ChunkSet[]>(`/documents/${varDoc}/chunk-sets`), enabled: !!varDoc });

  const body = useMemo(() => ({
    query: query.trim(),
    kb_ids: kbIds,
    document_ids: docId ? [docId] : [],
    languages: language ? [language] : [],
    classifications: classes,
    source_types: sourceType ? [sourceType] : [],
    top_k: topK,
    vector_candidates: vecCand,
    keyword_candidates: kwCand,
    rrf_k: rrfK,
    min_similarity: minSim === "" ? null : Number(minSim),
    include_parent: includeParent,
  }), [query, kbIds, docId, language, classes, sourceType, topK, vecCand, kwCand, rrfK, minSim, includeParent]);

  const onErr = (e: unknown) => { setError(e); };
  const searchM = useMutation({ mutationFn: () => apiPost<SearchResponse>(`/search/${method}`, body), onSuccess: (r) => { setRun(r); setTab("results"); setError(null); }, onError: onErr });
  const compareM = useMutation({ mutationFn: () => apiPost<CompareResponse>("/search/compare", { ...body, methods: METHODS }), onSuccess: (r) => { setCompare(r); setTab("compare"); setError(null); }, onError: onErr });
  const variantsM = useMutation({
    mutationFn: () => {
      const sets = varSetsQ.data ?? [];
      return apiPost<CompareResponse>("/search/compare", {
        ...body,
        variants: varSets.map((id) => {
          const s = sets.find((x) => x.id === id);
          return { label: s ? `${s.status} · ${s.strategy} ${s.config.chunk_size}/${s.config.chunk_overlap}` : id.slice(0, 8), method, chunk_set_ids: [id] };
        }),
      });
    },
    onSuccess: (r) => { setVariants(r); setError(null); },
    onError: onErr,
  });
  const contextM = useMutation({ mutationFn: () => apiPost<ContextPackage>("/search/context-preview", { ...body, method, budget_tokens: budget, record: false }), onSuccess: (r) => { setContext(r); setTab("context"); setError(null); }, onError: onErr });
  const busy = searchM.isPending || compareM.isPending || contextM.isPending;
  const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

  return (
    <div className="space-y-4" data-testid="search-lab">
      <PageHeader title={t("Search Lab")} description="Retrieve and inspect knowledge chunks. Phase 1 returns retrieved chunks only and never generates an AI answer." />
      <div className="grid gap-4 xl:grid-cols-12">
        <Card className="xl:col-span-4" bodyClassName="p-3">
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (body.query) searchM.mutate(); }}>
            <Field label={t("Query")} htmlFor="sl-query">
              <Textarea id="sl-query" data-testid="search-query" rows={3} value={query} onChange={(e) => setQuery(e.target.value)} maxLength={1000} placeholder="Customer cannot connect to VPS through SSH." className="font-sans text-sm"
                onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && body.query) searchM.mutate(); }} />
            </Field>
            <fieldset>
              <legend className="mb-1 text-sm font-medium">{t("Method")}</legend>
              <div className="flex gap-1" role="radiogroup">
                {METHODS.map((m) => (
                  <label key={m} className={`flex-1 cursor-pointer rounded-md border px-2 py-1.5 text-center text-sm ${method === m ? "border-primary bg-primary/10 text-primary" : "border-border"}`}>
                    <input type="radio" className="sr-only" name="method" value={m} checked={method === m} onChange={() => setMethod(m)} data-testid={`method-${m}`} />
                    {t(methodLabel(m))}
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Top-k" htmlFor="sl-k"><Input id="sl-k" type="number" min={1} max={50} value={topK} onChange={(e) => setTopK(Math.max(1, Math.min(50, Number(e.target.value) || 1)))} /></Field>
              <Field label="Min similarity" htmlFor="sl-min" hint="Optional, semantic only"><Input id="sl-min" type="number" step={0.01} min={-1} max={1} value={minSim} onChange={(e) => setMinSim(e.target.value)} placeholder="none" /></Field>
            </div>
            <fieldset>
              <legend className="mb-1 text-sm font-medium">{t("Knowledge Bases")}</legend>
              <div className="max-h-32 space-y-1 overflow-auto rounded-md border border-border p-2" data-testid="kb-filter">
                {(kbs.data?.items ?? []).length === 0 && <p className="text-xs text-muted">{t("No data yet")}</p>}
                {(kbs.data?.items ?? []).map((k) => <Checkbox key={k.id} testId={`kb-option-${k.name}`} label={<span className="text-xs">{k.name}</span>} checked={kbIds.includes(k.id)} onChange={() => { setKbIds((l) => toggle(l, k.id)); setDocId(""); }} />)}
              </div>
              <p className="mt-1 text-[11px] text-muted">None selected = all knowledge bases you can access.</p>
            </fieldset>
            <div className="grid grid-cols-2 gap-2">
              <Field label={t("Document")} htmlFor="sl-doc">
                <Select id="sl-doc" value={docId} onChange={(e) => setDocId(e.target.value)}>
                  <option value="">Any</option>
                  {(docs.data?.items ?? []).map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
                </Select>
              </Field>
              <Field label={t("Language")} htmlFor="sl-lang">
                <Select id="sl-lang" value={language} onChange={(e) => setLanguage(e.target.value)}>
                  <option value="">Any</option><option value="en">English</option><option value="km">ខ្មែរ Khmer</option><option value="mixed">Mixed</option>
                </Select>
              </Field>
            </div>
            <details className="rounded-md border border-border px-2 py-1">
              <summary className="cursor-pointer text-sm">Metadata filters and advanced</summary>
              <div className="mt-2 space-y-2">
                <fieldset><legend className="mb-1 text-xs font-medium">{t("Classification")}</legend>
                  <div className="flex flex-wrap gap-3">{CLASSIFICATIONS.map((c) => <Checkbox key={c} label={<span className="text-xs">{t(c)}</span>} checked={classes.includes(c)} onChange={() => setClasses((l) => toggle(l, c))} />)}</div>
                </fieldset>
                <Field label="Source type" htmlFor="sl-src">
                  <Select id="sl-src" value={sourceType} onChange={(e) => setSourceType(e.target.value)}>
                    <option value="">Any</option><option value="upload">upload</option><option value="manual">manual</option><option value="ticket_import">ticket_import</option><option value="connector">connector</option>
                  </Select>
                </Field>
                <div className="grid grid-cols-3 gap-2">
                  <Field label="Semantic cand." htmlFor="sl-vc"><Input id="sl-vc" type="number" min={1} max={200} value={vecCand} onChange={(e) => setVecCand(Number(e.target.value) || 30)} /></Field>
                  <Field label="Keyword cand." htmlFor="sl-kc"><Input id="sl-kc" type="number" min={1} max={200} value={kwCand} onChange={(e) => setKwCand(Number(e.target.value) || 30)} /></Field>
                  <Field label="RRF k" htmlFor="sl-rrf"><Input id="sl-rrf" type="number" min={1} max={1000} value={rrfK} onChange={(e) => setRrfK(Number(e.target.value) || 60)} /></Field>
                </div>
                <Checkbox label={<span className="text-xs">Include parent context (parent-child chunk sets)</span>} checked={includeParent} onChange={setIncludeParent} />
                <Field label="Context budget (tokens)" htmlFor="sl-budget"><Input id="sl-budget" type="number" min={256} max={7000} value={budget} onChange={(e) => setBudget(Number(e.target.value) || 3000)} /></Field>
              </div>
            </details>
            <div className="grid gap-2">
              <Button type="submit" variant="primary" icon={<SearchIcon className="size-4" />} loading={searchM.isPending} disabled={!body.query} data-testid="run-search">{t("Search")}</Button>
              <div className="grid grid-cols-2 gap-2">
                <Button icon={<GitCompare className="size-4" />} loading={compareM.isPending} disabled={!body.query || busy} onClick={() => compareM.mutate()} data-testid="compare-methods">{t("Compare methods")}</Button>
                <Button icon={<Layers className="size-4" />} loading={contextM.isPending} disabled={!body.query || busy} onClick={() => contextM.mutate()} data-testid="context-preview">{t("Context package preview")}</Button>
              </div>
            </div>
          </form>
        </Card>

        <section className="min-w-0 xl:col-span-8" aria-live="polite">
          <p className="mb-2 flex items-center gap-1.5 text-xs text-muted"><Info className="size-3.5" aria-hidden />{t("Scores rank results; they are not probabilities of correctness.")} Only chunks you are authorized to read are searched.</p>
          {error ? <div className="mb-3"><InlineError error={error} /></div> : null}
          <Tabs label="Search views" value={tab} onChange={setTab} tabs={[
            { value: "results", label: t("Results"), testId: "tab-results" },
            { value: "compare", label: t("Compare methods"), testId: "tab-compare" },
            { value: "variants", label: "Compare chunking versions", testId: "tab-variants" },
            { value: "context", label: t("Context package preview"), testId: "tab-context" },
          ]} />

          {tab === "results" && (!run ? <EmptyState icon={<SearchIcon className="size-8" />} title="Run a search" description="Results show semantic similarity, keyword score, each rank and the final RRF score for every retrieved chunk." /> : (
            <div className="space-y-3" data-testid="results-panel">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <RunHeader run={run} />
                {run.run_id && (
                  <div className="flex flex-wrap gap-2">
                    {can("evaluation.manage") && <Button size="sm" icon={<Save className="size-3.5" />} onClick={() => setSaveOpen(true)}>{t("Save test query")}</Button>}
                    <a href={`/api/v1/search/runs/${run.run_id}/export?format=csv`} download><Button size="sm" icon={<Download className="size-3.5" />}>CSV</Button></a>
                    <a href={`/api/v1/search/runs/${run.run_id}/export?format=json`} target="_blank" rel="noreferrer"><Button size="sm" icon={<Download className="size-3.5" />}>JSON</Button></a>
                  </div>
                )}
              </div>
              {run.results.length === 0 ? <EmptyState title={t("No results")} description="Nothing matched among the published chunks you can access." /> : run.results.map((r) => (
                <ResultCard key={r.chunk_id} r={r} model={run.embedding_model} onError={(e) => toast("error", String((e as Error).message))} />
              ))}
            </div>
          ))}

          {tab === "compare" && (!compare ? <EmptyState title={t("Compare methods")} description="Runs semantic, keyword and hybrid retrieval for the same query and shows them side by side." /> : (
            <div className="space-y-3" data-testid="compare-panel">
              <Card title="Result overlap (Jaccard of chunk ids)" bodyClassName="p-2">
                <Table>
                  <thead><tr><th />{compare.labels.map((l) => <th key={l}>{methodLabel(l)}</th>)}</tr></thead>
                  <tbody>{compare.overlap_jaccard.map((row, i) => <tr key={i}><td className="font-medium">{methodLabel(compare.labels[i])}</td>{row.map((v, j) => <td key={j} className="tabular-nums">{v.toFixed(2)}</td>)}</tr>)}</tbody>
                </Table>
              </Card>
              <div className="grid gap-3 lg:grid-cols-3">
                {compare.runs.map((r) => (
                  <div key={r.label ?? r.method} className="min-w-0 space-y-2" data-testid={`compare-column-${r.method}`}>
                    <RunHeader run={r} />
                    {r.results.length === 0 ? <p className="text-sm text-muted">{t("No results")}</p> : r.results.map((x) => <ResultCard key={x.chunk_id} r={x} model={r.embedding_model} compact />)}
                  </div>
                ))}
              </div>
            </div>
          ))}

          {tab === "variants" && (
            <div className="space-y-3">
              <Card title="Compare chunking configurations and versions" bodyClassName="space-y-3 p-3">
                <p className="text-xs text-muted">Experiment scope: searches the approved chunks of the selected chunk sets (including drafts and superseded versions) instead of the published version. Requires embeddings for those chunks. Uses the current query, filters and method ({method}).</p>
                <Field label={t("Document")} htmlFor="var-doc">
                  <Select id="var-doc" value={varDoc} onChange={(e) => { setVarDoc(e.target.value); setVarSets([]); }}>
                    <option value="">{t("Select a document")}</option>
                    {(allDocs.data?.items ?? []).map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
                  </Select>
                </Field>
                {varSetsQ.data && (
                  <ul className="space-y-1">
                    {varSetsQ.data.map((s) => (
                      <li key={s.id} className="flex items-center gap-2 text-sm">
                        <Checkbox label={<span>{s.strategy} {s.config.chunk_size}/{s.config.chunk_overlap} · {s.counts.embedded}/{s.counts.approved} embedded · {fmtDate(s.created_at)}</span>} checked={varSets.includes(s.id)} disabled={!varSets.includes(s.id) && varSets.length >= 3} onChange={() => setVarSets((l) => toggle(l, s.id))} />
                        <StatusPill status={s.status} />
                      </li>
                    ))}
                  </ul>
                )}
                <Button variant="primary" disabled={!body.query || varSets.length < 1 || !can("chunk.preview")} loading={variantsM.isPending} onClick={() => variantsM.mutate()}>Run comparison</Button>
              </Card>
              {variants && (
                <div className="grid gap-3 lg:grid-cols-3">
                  {variants.runs.map((r, i) => (
                    <div key={i} className="min-w-0 space-y-2">
                      <RunHeader run={r} />
                      {r.results.length === 0 ? <p className="text-sm text-muted">{t("No results")}</p> : r.results.map((x) => <ResultCard key={x.chunk_id} r={x} model={r.embedding_model} compact />)}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === "context" && (!context ? <EmptyState title={t("Context package preview")} description="Shows the numbered sources a language model would receive. Nothing is sent to any model here; the Ask page shows the exact, policy-checked prompt." /> : (
            <div className="space-y-3" data-testid="context-panel">
              <p className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm font-medium" role="note">{t("Phase 1: preview only — not sent to any language model")}</p>
              <div className="flex flex-wrap gap-3 text-xs text-muted">
                <span>{context.sources.length} sources</span><span>{context.token_count} / {context.budget_tokens} tokens</span>
                {context.truncated && <Badge tone="warning">truncated to budget</Badge>}<span>LLM connected: no</span>
              </div>
              <Card title="Assembled context (no answer is generated)" bodyClassName="p-3">
                <pre className="max-h-[60vh] overflow-auto whitespace-pre-wrap text-xs leading-relaxed" data-testid="context-prompt">{context.prompt_preview}</pre>
              </Card>
            </div>
          ))}
        </section>
      </div>
      {saveOpen && run?.run_id && <SaveQueryModal runId={run.run_id} onClose={() => setSaveOpen(false)} />}
    </div>
  );
}
