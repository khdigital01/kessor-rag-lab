import type { Chunk, PreviewChunk } from "@/lib/types";

/** Common view model for persisted chunks and unsaved preview chunks. */
export interface ViewChunk {
  key: string;
  index: number;
  content: string;
  headingPath: string[];
  role: "standard" | "parent" | "child";
  parentKey: string | null;
  start: number | null;
  end: number | null;
  page: number | null;
  pageEnd: number | null;
  tokens: number;
  chars: number;
  embedTokens?: number;
  strategy?: string;
  review?: string;
  embedding?: string;
  searchable?: boolean;
  duplicate?: string | null;
  sensitive?: number;
  revisionCount?: number;
  contextPrefix: string;
  metadata: Record<string, unknown>;
  chunk?: Chunk;
}

export function fromChunk(c: Chunk): ViewChunk {
  return {
    key: c.id,
    index: c.chunk_index,
    content: c.content,
    headingPath: c.heading_path ?? [],
    role: c.chunk_role,
    parentKey: c.parent_chunk_id,
    start: c.start_offset,
    end: c.end_offset,
    page: c.source_page,
    pageEnd: c.source_page_end,
    tokens: c.token_count,
    chars: c.char_count,
    embedTokens: typeof c.metadata?.embed_tokens === "number" ? (c.metadata.embed_tokens as number) : undefined,
    strategy: c.strategy,
    review: c.review_status,
    embedding: c.embedding_status,
    searchable: c.searchable,
    duplicate: c.duplicate_kind,
    sensitive: c.sensitive_flags?.total ?? 0,
    revisionCount: c.revision_count,
    contextPrefix: c.context_prefix,
    metadata: c.metadata ?? {},
    chunk: c,
  };
}

export function fromPreview(c: PreviewChunk, strategy: string): ViewChunk {
  return {
    key: `p${c.index}`,
    index: c.index,
    content: c.content,
    headingPath: c.heading_path ?? [],
    role: c.role,
    parentKey: c.parent_index !== null && c.parent_index !== undefined ? `p${c.parent_index}` : null,
    start: c.start_offset,
    end: c.end_offset,
    page: c.source_page,
    pageEnd: c.source_page_end,
    tokens: c.token_count,
    chars: c.char_count,
    embedTokens: c.embed_tokens,
    strategy,
    duplicate: c.duplicate_kind,
    sensitive: c.sensitive?.total ?? 0,
    contextPrefix: c.context_prefix,
    metadata: c.metadata ?? {},
  };
}
