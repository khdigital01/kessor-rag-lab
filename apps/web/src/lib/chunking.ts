import type { ChunkConfig } from "./types";

/** Mirrors packages/chunking/config.py so users see errors before the request is sent. */
export const MODEL_MAX_TOKENS = 8192;
export const PREFIX_TOKEN_BUDGET = 128;
export const MAX_CHUNK_SIZE = MODEL_MAX_TOKENS - PREFIX_TOKEN_BUDGET;

export const DEFAULT_CONFIG: ChunkConfig = {
  strategy: "heading_recursive",
  chunk_size: 500,
  chunk_overlap: 80,
  min_chunk_size: 40,
  preserve_headings: true,
  preserve_paragraphs: true,
  preserve_table_headers: true,
  include_document_title: true,
  include_section_title: true,
  remove_empty: true,
  detect_duplicates: true,
  near_duplicate_threshold: 0.9,
  parent_chunk_size: 1500,
  child_chunk_size: 250,
  rows_per_chunk: null,
  semantic_breakpoint_percentile: 90,
};

export function validateConfig(c: ChunkConfig): string[] {
  const e: string[] = [];
  if (!Number.isInteger(c.chunk_size) || c.chunk_size <= 0) e.push("Chunk size must be positive");
  if (c.chunk_overlap < 0) e.push("Overlap cannot be negative");
  if (c.chunk_size > 0 && c.chunk_overlap >= c.chunk_size) e.push("Overlap must be smaller than chunk size");
  if (c.chunk_size > MAX_CHUNK_SIZE) e.push(`Chunk size must be at most ${MAX_CHUNK_SIZE} tokens (embedding model limit ${MODEL_MAX_TOKENS})`);
  if (c.min_chunk_size < 0) e.push("Minimum chunk size cannot be negative");
  if (c.chunk_size > 0 && c.min_chunk_size >= c.chunk_size) e.push("Minimum chunk size must be smaller than chunk size");
  if (c.strategy === "parent_child") {
    if (c.child_chunk_size <= 0 || c.parent_chunk_size <= 0) e.push("Parent and child chunk sizes must be positive");
    else if (c.child_chunk_size >= c.parent_chunk_size) e.push("Child chunk size must be smaller than parent chunk size");
    if (c.parent_chunk_size > MAX_CHUNK_SIZE) e.push(`Parent chunk size must be at most ${MAX_CHUNK_SIZE} tokens`);
    if (c.chunk_overlap >= c.child_chunk_size) e.push("Overlap must be smaller than the child chunk size");
  }
  if (c.rows_per_chunk !== null && c.rows_per_chunk !== undefined && c.rows_per_chunk <= 0) e.push("Rows per chunk must be positive");
  if (c.semantic_breakpoint_percentile < 50 || c.semantic_breakpoint_percentile > 99)
    e.push("Semantic breakpoint percentile must be between 50 and 99");
  return e;
}

export interface Span {
  key: string;
  start: number;
  end: number;
  role?: string;
}

export interface Overlap {
  start: number;
  end: number;
  between: [string, string];
}

/** Overlapping regions between consecutive spans (sorted by start). */
export function overlaps(spans: Span[]): Overlap[] {
  const sorted = [...spans].filter((s) => s.end > s.start).sort((a, b) => a.start - b.start || a.end - b.end);
  const out: Overlap[] = [];
  for (let i = 1; i < sorted.length; i++) {
    const prev = sorted[i - 1];
    const cur = sorted[i];
    const end = Math.min(prev.end, cur.end);
    if (end > cur.start) out.push({ start: cur.start, end, between: [prev.key, cur.key] });
  }
  return out;
}

/** Fraction of [0,total) covered by the union of spans. */
export function coverage(spans: Span[], total: number): number {
  if (total <= 0) return 0;
  const sorted = [...spans].sort((a, b) => a.start - b.start);
  let covered = 0;
  let lastEnd = -1;
  for (const s of sorted) {
    if (s.end > lastEnd) {
      covered += s.end - Math.max(s.start, lastEnd);
      lastEnd = s.end;
    }
  }
  return Math.min(1, covered / total);
}

export interface Segment {
  start: number;
  end: number;
  highlight: boolean;
  match: boolean;
  anchor: boolean;
}

/** Split text [0,length) at anchor offsets and highlight ranges for rendering. */
export function segments(
  length: number,
  anchors: number[],
  highlight: [number, number] | null,
  match: [number, number] | null,
): Segment[] {
  const cuts = new Set<number>([0, length]);
  for (const a of anchors) if (a > 0 && a < length) cuts.add(a);
  for (const r of [highlight, match]) {
    if (!r) continue;
    cuts.add(Math.max(0, Math.min(length, r[0])));
    cuts.add(Math.max(0, Math.min(length, r[1])));
  }
  const anchorSet = new Set(anchors);
  const points = [...cuts].sort((a, b) => a - b);
  const out: Segment[] = [];
  for (let i = 0; i < points.length - 1; i++) {
    const s = points[i];
    const e = points[i + 1];
    if (e <= s) continue;
    out.push({
      start: s,
      end: e,
      highlight: !!highlight && s >= highlight[0] && e <= highlight[1],
      match: !!match && s >= match[0] && e <= match[1],
      anchor: anchorSet.has(s),
    });
  }
  return out;
}

/** Case-insensitive occurrences of `needle` in `text`. */
export function findAll(text: string, needle: string, limit = 500): [number, number][] {
  if (!needle) return [];
  const hay = text.toLocaleLowerCase();
  const n = needle.toLocaleLowerCase();
  const out: [number, number][] = [];
  let i = hay.indexOf(n);
  while (i >= 0 && out.length < limit) {
    out.push([i, i + n.length]);
    i = hay.indexOf(n, i + Math.max(1, n.length));
  }
  return out;
}
