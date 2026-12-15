"use client";

import { useMutation } from "@tanstack/react-query";
import clsx from "clsx";
import { Check, Copy, ExternalLink, Scissors, ThumbsDown, ThumbsUp } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Badge, Button } from "@/components/ui";
import { apiPost } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtScore, shortId } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { SearchResult } from "@/lib/types";

export function ResultCard({ r, model, compact, onError }: { r: SearchResult; model?: { key: string; revision: string } | null; compact?: boolean; onError?: (e: unknown) => void }) {
  const t = useT();
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const [feedback, setFeedback] = useState<"relevant" | "irrelevant" | null>(null);
  const fb = useMutation({
    mutationFn: (v: "relevant" | "irrelevant" | null) => apiPost<{ feedback: string | null }>(`/search/results/${r.result_id}/feedback`, { relevance: v }),
    onSuccess: (res) => setFeedback((res.feedback as "relevant" | "irrelevant" | null) ?? null),
    onError,
  });
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(r.chunk_id);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard unavailable */
    }
  };
  const heading = r.heading_path?.length ? r.heading_path.join(" › ") : r.heading;
  return (
    <article className="rounded-lg border border-border bg-surface p-3" data-testid="search-result" data-document-id={r.document_id} data-heading={heading ?? ""}>
      <header className="flex flex-wrap items-start gap-2">
        <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-sm font-semibold text-primary" aria-label={`Rank ${r.rank}`}>{r.rank}</span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-semibold" data-testid="result-document">{r.document_title}</div>
          {heading && <div className="truncate text-xs text-primary" data-testid="result-heading">{heading}</div>}
          <div className="mt-0.5 flex flex-wrap gap-x-3 text-[11px] text-muted">
            <span>{t("Page")} {r.source_page ?? "—"}</span>
            <span>{r.kb_name}</span>
            <span>{r.token_count} tokens</span>
            {r.chunk_set_status !== "published" && <Badge tone="warning">{r.chunk_set_status} set</Badge>}
          </div>
        </div>
        <div className="grid grid-cols-3 gap-2 text-right text-[11px] tabular-nums" aria-label="Scores">
          <div title="Cosine similarity = 1 − cosine distance (local BGE-M3 vectors in pgvector)"><div className="text-muted">semantic</div><div className="font-medium" data-testid="score-vector">{fmtScore(r.vector_similarity)}</div>{r.vector_rank && <div className="text-muted">#{r.vector_rank}</div>}</div>
          <div title="PostgreSQL ts_rank_cd + exact-identifier boost (lexical rank, not BM25)"><div className="text-muted">keyword</div><div className="font-medium" data-testid="score-keyword">{fmtScore(r.keyword_score)}</div>{r.keyword_rank && <div className="text-muted">#{r.keyword_rank}</div>}</div>
          <div title="Reciprocal Rank Fusion: Σ 1/(k + rank)"><div className="text-muted">RRF</div><div className="font-medium" data-testid="score-hybrid">{fmtScore(r.hybrid_score, 5)}</div></div>
        </div>
      </header>
      {(r.matched_identifiers?.length ?? 0) > 0 && (
        <div className="mt-1.5 flex flex-wrap items-center gap-1 text-[11px]" data-testid="matched-identifiers">
          <span className="text-muted">exact match:</span>
          {r.matched_identifiers!.map((m) => <Badge key={`${m.kind}:${m.value}`} tone="success" title={m.kind}><code>{m.value}</code></Badge>)}
        </div>
      )}
      {!compact && <WhySelected r={r} />}
      <p className={clsx("mt-2 whitespace-pre-wrap break-words text-[13px] leading-relaxed", !open && (compact ? "line-clamp-3" : "line-clamp-5"))} data-testid="result-content">{r.content}</p>
      {r.parent_context && open && (
        <details className="mt-2 rounded bg-subtle p-2 text-xs"><summary className="cursor-pointer">Parent context</summary><p className="mt-1 whitespace-pre-wrap">{r.parent_context.content}</p></details>
      )}
      <footer className="mt-2 flex flex-wrap items-center gap-1.5">
        <Button size="sm" variant="ghost" onClick={() => setOpen((o) => !o)} aria-expanded={open}>{open ? "Collapse" : "Expand"}</Button>
        <Link href={`/documents/${r.document_id}`} data-testid="open-source-document"><Button size="sm" variant="ghost" icon={<ExternalLink className="size-3.5" />}>{t("Open document")}</Button></Link>
        {can("chunk.preview") && <Link href={`/chunking-studio?document=${r.document_id}&set=${r.chunk_set_id}&chunk=${r.chunk_id}`}><Button size="sm" variant="ghost" icon={<Scissors className="size-3.5" />}>{t("Open in Chunking Studio")}</Button></Link>}
        {r.result_id && !compact && (
          <span className="flex items-center gap-1" role="group" aria-label="Relevance feedback">
            <Button size="sm" variant={feedback === "relevant" ? "success" : "secondary"} aria-pressed={feedback === "relevant"} icon={<ThumbsUp className="size-3.5" />} loading={fb.isPending && fb.variables === "relevant"} onClick={() => fb.mutate(feedback === "relevant" ? null : "relevant")} data-testid="mark-relevant">{t("Relevant")}</Button>
            <Button size="sm" variant={feedback === "irrelevant" ? "danger" : "secondary"} aria-pressed={feedback === "irrelevant"} icon={<ThumbsDown className="size-3.5" />} loading={fb.isPending && fb.variables === "irrelevant"} onClick={() => fb.mutate(feedback === "irrelevant" ? null : "irrelevant")}>{t("Irrelevant")}</Button>
          </span>
        )}
        <button type="button" onClick={copy} className="ml-auto flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-muted hover:bg-subtle" title={r.chunk_id}>
          {copied ? <Check className="size-3" /> : <Copy className="size-3" />} chunk {shortId(r.chunk_id)}
        </button>
      </footer>
      {!compact && (
        <div className="mt-1 text-[11px] text-muted">
          {r.chunking_strategy} · size {r.chunk_size ?? "?"} · overlap {r.chunk_overlap ?? "?"}{r.configuration_name ? ` · ${r.configuration_name}` : ""}
          {model && ` · ${model.key}@${model.revision.slice(0, 12)}`}
        </div>
      )}
    </article>
  );
}

/** Explains the final rank with the measured values of this run (nothing here is synthetic). */
function WhySelected({ r }: { r: SearchResult }) {
  const sem = r.scores?.semantic;
  const kw = r.scores?.keyword;
  const rrf = r.scores?.rrf;
  if (!sem && !kw) return null;
  const parts: string[] = [];
  if (sem) parts.push(`semantic rank #${sem.rank} (similarity ${sem.similarity.toFixed(4)}${sem.distance !== null ? `, distance ${sem.distance.toFixed(4)}` : ""})`);
  else if (rrf) parts.push("not in the semantic candidates");
  if (kw) parts.push(`keyword rank #${kw.rank} (ts_rank_cd ${kw.fts_rank.toFixed(4)}${kw.exact_matches ? ` + ${kw.exact_matches} exact identifier${kw.exact_matches > 1 ? "s" : ""}` : ""})`);
  else if (rrf) parts.push("not in the keyword candidates (contributes 0)");
  const contribs = rrf ? Object.entries(rrf.contributions) : [];
  return (
    <details className="mt-1.5 rounded bg-subtle px-2 py-1 text-[11px]" data-testid="why-selected">
      <summary className="cursor-pointer text-muted">Why rank {r.final_rank ?? r.rank}?</summary>
      <p className="mt-1">{parts.join(" · ")}</p>
      {rrf && contribs.length > 0 && (
        <p className="mt-0.5 font-mono tabular-nums">
          RRF = {contribs.map(([list, c]) => `1/(k+${c.rank}) [${list}] = ${c.contribution.toFixed(5)}`).join(" + ")} = {rrf.score.toFixed(5)}
        </p>
      )}
    </details>
  );
}
