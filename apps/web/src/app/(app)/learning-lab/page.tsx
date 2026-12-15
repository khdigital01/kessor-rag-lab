"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Binary, Calculator, Info, Type } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Badge, Button, Card, Checkbox, EmptyState, Field, InlineError, Input, KV, PageHeader, Table, Tabs, Textarea } from "@/components/ui";
import { apiGet, apiPost } from "@/lib/api";
import { fmtBytes, fmtMs, shortId } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { EmbedResponse, SearchConfig, SearchResponse, TokenizeResponse } from "@/lib/types";

type Tab = "tokenizer" | "embedding" | "rrf";

const TOKEN_EXAMPLES = ["MySQL refuses", "MySQL refuses connections on port 3306", "មិនអាចភ្ជាប់ទៅ MySQL បានទេ", "CVE-2024-3094 affects xz 5.6.0"];

function Explain({ children }: { children: string }) {
  const t = useT();
  return <p className="flex gap-1.5 rounded-md bg-subtle px-3 py-2 text-xs leading-relaxed"><Info className="mt-0.5 size-3.5 shrink-0 text-primary" aria-hidden />{t(children)}</p>;
}

function TokenizerLab() {
  const t = useT();
  const [text, setText] = useState(TOKEN_EXAMPLES[0]);
  const [special, setSpecial] = useState(true);
  const m = useMutation({ mutationFn: () => apiPost<TokenizeResponse>("/lab/tokenize", { text, add_special_tokens: special }) });
  const d = m.data;
  return (
    <div className="grid gap-4 xl:grid-cols-12">
      <Card className="xl:col-span-4" title={t("Tokenizer Inspector")} bodyClassName="space-y-3 p-3">
        <Field label="Text" htmlFor="tok-text"><Textarea id="tok-text" data-testid="tok-text" rows={4} value={text} maxLength={5000} onChange={(e) => setText(e.target.value)} className="font-sans text-sm" /></Field>
        <div className="flex flex-wrap gap-1">{TOKEN_EXAMPLES.map((x) => <Button key={x} size="sm" variant="ghost" onClick={() => setText(x)}>{x}</Button>)}</div>
        <Checkbox label={<span className="text-xs">Add special tokens (&lt;s&gt; … &lt;/s&gt;) as the embedding model does</span>} checked={special} onChange={setSpecial} />
        <Button variant="primary" icon={<Type className="size-4" />} loading={m.isPending} disabled={!text.trim()} onClick={() => m.mutate()} data-testid="run-tokenize">Tokenize locally</Button>
        <InlineError error={m.error} />
        <Explain>Token IDs identify vocabulary entries. They are positions in the tokenizer vocabulary, not meanings and not embedding vectors.</Explain>
        <Explain>Vocabulary scores are the log probabilities the Unigram model learned. The tokenizer picks the segmentation with the highest total score. They are not cosine similarity scores.</Explain>
      </Card>
      <div className="min-w-0 space-y-3 xl:col-span-8" aria-live="polite">
        {!d ? <EmptyState icon={<Type className="size-8" />} title="Run the tokenizer" description="Shows the real BGE-M3 segmentation read from the pinned tokenizer.json. Nothing is estimated." /> : (
          <>
            <Card title="Counts" bodyClassName="p-3" testId="tok-counts">
              <KV items={[
                ["Characters", d.character_count],
                ["Words (split on spaces)", <span key="w">{d.whitespace_word_count} <span className="text-xs text-muted">— {d.word_count_note}</span></span>],
                ["Tokens (actual)", <strong key="t" data-testid="tok-count">{d.token_count}</strong>],
                ["Content / special tokens", `${d.content_token_count} / ${d.special_token_count}`],
                ["Segmentation log probability", d.segmentation_log_probability?.toFixed(4) ?? "—"],
                ["Tokenizer", `${d.tokenizer.name} @ ${d.tokenizer.revision.slice(0, 12)} · ${d.tokenizer.model_type} · vocabulary ${d.tokenizer.vocabulary_size.toLocaleString()}`],
                ["Special tokens", d.tokenizer.special_tokens.map((x) => `${x.token} = ${x.id}`).join("   ")],
                ["Pipeline-normalized text", <code key="n" className="whitespace-pre-wrap">{d.pipeline_normalized_text}</code>],
                ["Tokenizer-normalized text", <code key="tn" className="whitespace-pre-wrap">{d.tokenizer_normalized_text}</code>],
                ["Time", fmtMs(d.elapsed_ms)],
              ]} />
            </Card>
            <Card title="Tokens" bodyClassName="p-2">
              <div className="mb-2 flex flex-wrap gap-1" aria-label="Segmentation">
                {d.tokens.map((x, i) => <span key={i} className={`rounded border px-1.5 py-0.5 font-mono text-xs ${x.special ? "border-warning/50 bg-warning/10" : "border-primary/40 bg-primary/5"}`} title={`id ${x.id}`}>{x.piece}</span>)}
              </div>
              <Table>
                <thead><tr><th>#</th><th>Piece</th><th>Token ID</th><th>Vocabulary score</th><th>Covers text</th><th>Offsets</th></tr></thead>
                <tbody data-testid="tok-table">
                  {d.tokens.map((x, i) => (
                    <tr key={i}>
                      <td className="tabular-nums">{i + 1}</td>
                      <td><code>{x.piece}</code>{x.special && <Badge tone="warning">special</Badge>}{x.word_start_marker && <Badge>word start</Badge>}</td>
                      <td className="tabular-nums">{x.id}</td>
                      <td className="tabular-nums">{x.score === null ? "—" : x.score.toFixed(4)}</td>
                      <td><code>{x.text || "—"}</code></td>
                      <td className="tabular-nums text-muted">{x.start === null ? "—" : `${x.start}–${x.end}`}</td>
                    </tr>
                  ))}
                </tbody>
              </Table>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-muted">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>
            </Card>
          </>
        )}
      </div>
    </div>
  );
}

function EmbeddingLab() {
  const t = useT();
  const [a, setA] = useState("MySQL refuses connections");
  const [b, setB] = useState("Cannot connect to database server");
  const m = useMutation({ mutationFn: () => apiPost<EmbedResponse>("/lab/embed", { texts: b.trim() ? [a, b] : [a] }) });
  const d = m.data;
  return (
    <div className="grid gap-4 xl:grid-cols-12">
      <Card className="xl:col-span-4" title={t("Embedding Inspector")} bodyClassName="space-y-3 p-3">
        <Field label="Text A" htmlFor="emb-a"><Textarea id="emb-a" rows={3} value={a} maxLength={4000} onChange={(e) => setA(e.target.value)} className="font-sans text-sm" /></Field>
        <Field label="Text B (optional, for cosine similarity)" htmlFor="emb-b"><Textarea id="emb-b" rows={3} value={b} maxLength={4000} onChange={(e) => setB(e.target.value)} className="font-sans text-sm" /></Field>
        <div className="flex flex-wrap gap-1">
          <Button size="sm" variant="ghost" onClick={() => { setA("MySQL refuses connections"); setB("Database connection rejected"); }}>synonyms</Button>
          <Button size="sm" variant="ghost" onClick={() => { setA("MySQL refuses connections"); setB("មិនអាចភ្ជាប់ទៅមូលដ្ឋានទិន្នន័យ MySQL បានទេ"); }}>English ↔ Khmer</Button>
          <Button size="sm" variant="ghost" onClick={() => { setA("MySQL refuses connections"); setB("How to bake bread at home"); }}>unrelated</Button>
        </div>
        <Button variant="primary" icon={<Binary className="size-4" />} loading={m.isPending} disabled={!a.trim()} onClick={() => m.mutate()} data-testid="run-embed">Embed locally</Button>
        <InlineError error={m.error} />
        <Explain>The embedding model turns the whole text into one vector of 1,024 numbers. Cosine similarity measures how closely two vectors point in the same direction.</Explain>
      </Card>
      <div className="min-w-0 space-y-3 xl:col-span-8" aria-live="polite">
        {!d ? <EmptyState icon={<Binary className="size-8" />} title="Embed a text" description="Runs the local BGE-M3 model in the embedding container. No text leaves the platform." /> : (
          <>
            {d.comparison && (
              <Card title="Cosine similarity (measured)" bodyClassName="p-3" testId="emb-comparison">
                <div className="flex flex-wrap items-baseline gap-4">
                  <div><div className="text-xs text-muted">similarity</div><div className="text-2xl font-semibold tabular-nums">{d.comparison.cosine_similarity.toFixed(4)}</div></div>
                  <div><div className="text-xs text-muted">distance</div><div className="text-lg tabular-nums">{d.comparison.cosine_distance.toFixed(4)}</div></div>
                </div>
                <p className="mt-1 text-xs text-muted">{d.comparison.note}</p>
              </Card>
            )}
            {d.items.map((it, i) => (
              <Card key={i} title={`Text ${i === 0 ? "A" : "B"}`} bodyClassName="p-3">
                <KV items={[
                  ["Input", it.text],
                  ["Input tokens", it.input_token_count],
                  ["Dimensions", it.dimensions],
                  ["Data type", d.data_type],
                  ["Vector norm", it.norm.toFixed(6)],
                  ["Min / max / mean", `${it.min} / ${it.max} / ${it.mean}`],
                  ["First values", <code key="v" className="break-all text-xs">[{it.first_values.join(", ")}, …]</code>],
                ]} />
              </Card>
            ))}
            <Card title="Storage estimate per vector" bodyClassName="p-3">
              <KV items={[
                ["Raw float32", `${fmtBytes(d.storage_estimate.raw_float32_bytes)} (${d.storage_estimate.raw_float32_bytes} bytes)`],
                ["pgvector value", `${d.storage_estimate.pgvector_value_bytes} bytes`],
                ["Formula", d.storage_estimate.formula],
                ["Model", `${d.model.name} @ ${d.model.revision.slice(0, 12)} · ${d.model.normalization} · ${d.model.device}`],
                ["Embedding time", `${fmtMs(d.embedding_latency_ms)} (round trip ${fmtMs(d.round_trip_ms)})`],
              ]} />
              <p className="mt-2 text-xs text-muted">{d.storage_estimate.note}</p>
            </Card>
          </>
        )}
      </div>
    </div>
  );
}

function RrfLab() {
  const t = useT();
  const cfg = useQuery({ queryKey: ["search-config"], queryFn: () => apiGet<SearchConfig>("/search/config"), staleTime: Infinity });
  const [query, setQuery] = useState("ssh connection refused on port 22");
  const [k, setK] = useState<number | null>(null);
  const m = useMutation({ mutationFn: () => apiPost<SearchResponse>("/search/hybrid", { query, top_k: 20, record: false }) });
  const run = m.data;
  const serverK = Number(run?.params.rrf_k ?? cfg.data?.rrf_k ?? 60);
  const kk = k ?? serverK;
  const rows = useMemo(() => {
    if (!run) return [];
    const r = run.results.map((x) => {
      const s = x.scores?.semantic?.rank ?? null;
      const w = x.scores?.keyword?.rank ?? null;
      const cs = s ? 1 / (kk + s) : 0;
      const cw = w ? 1 / (kk + w) : 0;
      return { x, s, w, cs, cw, total: cs + cw, measured: x.hybrid_score };
    });
    return r.sort((p, q) => q.total - p.total || Math.min(p.s ?? 1e9, p.w ?? 1e9) - Math.min(q.s ?? 1e9, q.w ?? 1e9) || p.x.chunk_id.localeCompare(q.x.chunk_id));
  }, [run, kk]);
  return (
    <div className="grid gap-4 xl:grid-cols-12">
      <Card className="xl:col-span-4" title={t("RRF calculator")} bodyClassName="space-y-3 p-3">
        <Field label={t("Query")} htmlFor="rrf-q"><Textarea id="rrf-q" rows={3} value={query} maxLength={1000} onChange={(e) => setQuery(e.target.value)} className="font-sans text-sm" /></Field>
        <Button variant="primary" icon={<Calculator className="size-4" />} loading={m.isPending} disabled={!query.trim()} onClick={() => { setK(null); m.mutate(); }} data-testid="run-rrf">Run hybrid search</Button>
        <Field label="k (recalculate in the browser)" htmlFor="rrf-k" hint={`Server value: ${serverK}. Changing k only re-ranks the 20 results already retrieved.`}>
          <Input id="rrf-k" type="number" min={1} max={1000} value={kk} onChange={(e) => setK(Math.max(1, Math.min(1000, Number(e.target.value) || 1)))} />
        </Field>
        <InlineError error={m.error} />
        <p className="rounded-md bg-subtle px-3 py-2 font-mono text-xs">RRF(chunk) = Σ 1 / (k + rank)</p>
        <Explain>Reciprocal Rank Fusion combines the semantic and keyword rankings. Each list adds 1/(k + rank); a chunk missing from a list adds 0 from that list. Ranks start at 1.</Explain>
      </Card>
      <div className="min-w-0 space-y-3 xl:col-span-8" aria-live="polite">
        {!run ? <EmptyState icon={<Calculator className="size-8" />} title="Run a hybrid search" description="Ranks come from a live search over the chunks you can read." /> : (
          <Card title={`Fusion table (k = ${kk})`} bodyClassName="p-2" testId="rrf-table">
            <p className="mb-2 text-xs text-muted">
              Semantic and keyword ranks are measured by the live search ({run.retrievers?.semantic.candidates ?? "?"} semantic and {run.retrievers?.keyword.candidates ?? "?"} keyword candidates).
              {kk !== serverK ? <strong className="text-warning"> The RRF column is recalculated in your browser with k = {kk}; the measured column used k = {serverK}.</strong> : " The RRF column equals the server's measured score."}
            </p>
            <Table>
              <thead><tr><th>#</th><th>Chunk</th><th>Semantic rank</th><th>1/(k+rank)</th><th>Keyword rank</th><th>1/(k+rank)</th><th>RRF</th><th>Measured (k={serverK})</th></tr></thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={r.x.chunk_id}>
                    <td className="tabular-nums">{i + 1}</td>
                    <td className="max-w-[16rem]"><div className="truncate text-xs font-medium" title={r.x.document_title}>{r.x.document_title}</div><div className="truncate text-[11px] text-muted">{(r.x.heading_path ?? []).join(" › ") || r.x.heading || shortId(r.x.chunk_id)}</div></td>
                    <td className="tabular-nums">{r.s ?? "—"}</td>
                    <td className="tabular-nums">{r.s ? r.cs.toFixed(5) : "0"}</td>
                    <td className="tabular-nums">{r.w ?? "—"}</td>
                    <td className="tabular-nums">{r.w ? r.cw.toFixed(5) : "0"}</td>
                    <td className="font-medium tabular-nums">{r.total.toFixed(5)}</td>
                    <td className="tabular-nums text-muted">{r.measured?.toFixed(5) ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </Card>
        )}
      </div>
    </div>
  );
}

export default function LearningLabPage() {
  const t = useT();
  const [tab, setTab] = useState<Tab>("tokenizer");
  // Deep links from the welcome page: /learning-lab?tab=embedding
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get("tab");
    if (q === "tokenizer" || q === "embedding" || q === "rrf") setTab(q);
  }, []);
  return (
    <div className="space-y-4" data-testid="learning-lab">
      <PageHeader title={t("Learning Lab")} description="Hands-on views of each retrieval step with values measured on this deployment: tokenization, embeddings and rank fusion." />
      <Tabs label="Lab exercises" value={tab} onChange={setTab} tabs={[
        { value: "tokenizer", label: t("Tokenizer Inspector"), testId: "tab-tokenizer" },
        { value: "embedding", label: t("Embedding Inspector"), testId: "tab-embedding" },
        { value: "rrf", label: t("RRF calculator"), testId: "tab-rrf" },
      ]} />
      {tab === "tokenizer" && <TokenizerLab />}
      {tab === "embedding" && <EmbeddingLab />}
      {tab === "rrf" && <RrfLab />}
    </div>
  );
}
