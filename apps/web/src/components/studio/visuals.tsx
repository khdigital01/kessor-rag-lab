"use client";

import clsx from "clsx";
import { StatTile } from "@/components/ui";
import { overlaps } from "@/lib/chunking";
import { fmtBytes, fmtNumber, fmtPct } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { ChunkSetCounts, ChunkStats } from "@/lib/types";
import type { ViewChunk } from "./model";

/** Document-length bar with chunk boundaries, overlap regions and a parent row for parent-child sets. */
export function ChunkBar({ chunks, total, selected, onSelect }: { chunks: ViewChunk[]; total: number; selected: string | null; onSelect: (key: string) => void }) {
  const placed = chunks.filter((c) => c.start !== null && c.end !== null && c.end > c.start);
  const parents = placed.filter((c) => c.role === "parent");
  const leaves = placed.filter((c) => c.role !== "parent");
  const ov = overlaps(leaves.map((c) => ({ key: c.key, start: c.start as number, end: c.end as number })));
  const pct = (n: number) => `${(100 * n) / Math.max(1, total)}%`;
  const row = (items: ViewChunk[], tone: "leaf" | "parent") => (
    <div className="relative h-6 w-full overflow-hidden rounded bg-subtle">
      {items.map((c, i) => (
        <button
          key={c.key}
          type="button"
          title={`#${c.index + 1} · ${c.tokens} tokens · ${c.headingPath.join(" > ")}`}
          aria-label={`Chunk ${c.index + 1}`}
          onClick={() => onSelect(c.key)}
          className={clsx(
            "absolute top-0 h-full border-r border-surface focus-visible:outline-2 focus-visible:outline-primary",
            tone === "parent" ? "bg-primary/25" : i % 2 ? "bg-primary/55" : "bg-primary/35",
            c.key === selected && "!bg-primary ring-2 ring-primary",
            c.review === "excluded" && "!bg-danger/40",
          )}
          style={{ left: pct(c.start as number), width: pct((c.end as number) - (c.start as number)) }}
        />
      ))}
      {tone === "leaf" &&
        ov.map((o, i) => (
          <div key={i} className="overlap-stripes pointer-events-none absolute top-0 h-full opacity-80" style={{ left: pct(o.start), width: pct(o.end - o.start) }} title="Overlap" />
        ))}
    </div>
  );
  return (
    <div className="space-y-1.5" data-testid="chunk-bar">
      {parents.length > 0 && (
        <div>
          <div className="mb-0.5 text-[11px] text-muted">Parent sections</div>
          {row(parents, "parent")}
        </div>
      )}
      <div>
        {parents.length > 0 && <div className="mb-0.5 text-[11px] text-muted">Searchable child chunks</div>}
        {row(leaves, "leaf")}
      </div>
      <div className="flex flex-wrap gap-3 text-[11px] text-muted">
        <span className="flex items-center gap-1"><span className="inline-block size-2.5 rounded-sm bg-primary/45" /> chunk</span>
        <span className="flex items-center gap-1"><span className="overlap-stripes inline-block size-2.5 rounded-sm" /> overlap ({ov.length})</span>
        <span className="flex items-center gap-1"><span className="inline-block size-2.5 rounded-sm bg-danger/40" /> excluded</span>
        <span>document length: {fmtNumber(total)} characters</span>
      </div>
    </div>
  );
}

export function Histogram({ stats }: { stats: ChunkStats }) {
  const bins = stats.histogram ?? [];
  if (!bins.length) return null;
  const max = Math.max(...bins.map((b) => b.count));
  return (
    <figure data-testid="token-histogram">
      <figcaption className="mb-1 text-[11px] text-muted">Token count distribution (searchable chunks)</figcaption>
      <div className="flex h-16 items-end gap-0.5" role="img" aria-label="Token count histogram">
        {bins.map((b) => (
          <div key={b.from} className="flex h-full flex-1 flex-col items-center justify-end" title={`${b.from}–${b.to} tokens: ${b.count}`}>
            <div className="w-full rounded-t bg-success/70" style={{ height: `${(100 * b.count) / Math.max(1, max)}%` }} />
          </div>
        ))}
      </div>
      <div className="flex justify-between text-[10px] text-muted">
        <span>{bins[0].from}</span>
        <span>{bins[bins.length - 1].to} tokens</span>
      </div>
    </figure>
  );
}

export function StatsTiles({ stats, counts }: { stats: ChunkStats; counts?: ChunkSetCounts | null }) {
  const t = useT();
  const items: [string, string, string?][] = [
    ["Original tokens", fmtNumber(stats.original_tokens)],
    [t("Total chunks"), fmtNumber(stats.total_chunks), stats.parent_chunks ? `+${stats.parent_chunks} parents` : undefined],
    ["Avg tokens", fmtNumber(stats.avg_tokens, 1), `median ${fmtNumber(stats.median_tokens)}`],
    ["Min / max tokens", `${fmtNumber(stats.min_tokens)} / ${fmtNumber(stats.max_tokens)}`, stats.over_size_chunks ? `${stats.over_size_chunks} over size` : undefined],
    ["Overlap", fmtPct(stats.overlap_pct), `coverage ${fmtPct(stats.coverage_pct)}`],
    ["Chunk tokens (with overlap)", fmtNumber(stats.total_chunk_tokens), stats.overlap_token_excess !== undefined ? `+${fmtNumber(stats.overlap_token_excess)} vs document` : undefined],
    ["Vector storage (est.)", stats.vector_bytes_estimate !== undefined ? fmtBytes(stats.vector_bytes_estimate) : "—", stats.pgvector_bytes_estimate !== undefined ? `${fmtBytes(stats.pgvector_bytes_estimate)} as pgvector values` : undefined],
    ["Duplicates", fmtNumber(stats.duplicate_chunks), `${stats.exact_duplicates ?? 0} exact · ${stats.near_duplicates ?? 0} near`],
    [t("Approved chunks"), counts ? fmtNumber(counts.approved) : "—", counts ? `${counts.excluded} excluded` : "preview"],
    [t("Embedded chunks"), counts ? fmtNumber(counts.embedded) : "—", counts ? `${counts.searchable} searchable` : "preview"],
    [t("Embedding coverage"), counts ? fmtPct(counts.embedding_coverage_pct) : "—"],
  ];
  return (
    <div className="grid grid-cols-3 gap-2" data-testid="chunk-stats">
      {items.map(([label, value, hint]) => (
        <StatTile key={label} label={<span className="text-xs">{label}</span>} value={<span className="text-lg">{value}</span>} hint={hint} />
      ))}
    </div>
  );
}
