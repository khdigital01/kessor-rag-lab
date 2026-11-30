export type Json = Record<string, unknown>;

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface Me {
  user: { id: string; email: string | null; display_name: string | null; subject: string; username: string | null };
  organization: { id: string; slug: string; name: string };
  roles: string[];
  permissions: string[];
  clearance: Classification;
  auth_method: string;
  account_type: "local" | "sso";
  must_change_password: boolean;
  csrf_token: string | null;
}

export interface AuthConfig {
  local_login: boolean;
  sso: boolean;
  sso_label: string;
}

export type Classification = "public" | "internal" | "confidential" | "restricted";
export const CLASSIFICATIONS: Classification[] = ["public", "internal", "confidential", "restricted"];

export interface KnowledgeBase {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  default_classification: Classification;
  visibility: "organization" | "restricted";
  auto_publish: boolean;
  default_chunking_config_id: string | null;
  language: string | null;
  created_at: string;
  updated_at: string;
  access_level?: number;
  documents?: number;
  indexed_documents?: number;
  searchable_chunks?: number;
  permissions?: KbGrant[];
  documents_by_status?: Record<string, number>;
  default_chunking_config?: { id: string; name: string; strategy: string; params: Json } | null;
}

export interface KbGrant {
  id?: string;
  principal_type: "user" | "role";
  user_id?: string | null;
  user_email?: string | null;
  user_name?: string | null;
  role_key?: string | null;
  access_level: "read" | "write" | "manage";
}

export interface Job {
  id: string;
  job_type: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  stage: string | null;
  progress: number;
  document_id: string | null;
  document_version_id: string | null;
  chunk_set_id: string | null;
  connector_id: string | null;
  attempts: number;
  max_attempts: number;
  cancel_requested: boolean;
  error_code: string | null;
  error_message: string | null;
  params: Json;
  result: Json;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  document_title?: string | null;
  events?: { level: string; stage: string | null; message: string; data: Json; created_at: string }[];
}

export interface DocumentItem {
  id: string;
  kb_id: string;
  title: string;
  source_type: string;
  original_filename: string | null;
  mime_type: string | null;
  file_size: number | null;
  source_uri: string | null;
  sha256: string | null;
  language: string | null;
  classification: Classification;
  status: string;
  status_detail: string | null;
  progress: number;
  active_version_id: string | null;
  latest_version_id: string | null;
  sensitive_flags: { counts?: Record<string, number>; high_risk?: string[]; total?: number };
  created_by: string | null;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
  searchable_chunks?: number;
}

export interface DocumentVersion {
  id: string;
  version_number: number;
  status: string;
  sha256: string;
  file_size: number | null;
  mime_type: string | null;
  original_filename: string | null;
  page_count: number | null;
  language: string | null;
  char_count: number | null;
  token_count: number | null;
  scan_result: Json;
  extraction_metadata: Json;
  created_at: string;
  extracted_at: string | null;
}

export interface DocumentDetail extends DocumentItem {
  kb_name: string | null;
  metadata: Json;
  versions: DocumentVersion[];
  chunk_sets: { id: string; status: string; strategy: string; document_version_id: string; stats: Json; created_at: string; published_at: string | null }[];
  jobs: Job[];
  acl: { id: string; principal_type: "user" | "role"; user_id: string | null; user_email: string | null; role_key: string | null; access: "read" | "write" }[];
}

export interface PageSpan {
  page: number;
  start: number;
  end: number;
  ocr?: boolean;
}

export interface SectionSpan {
  heading: string | null;
  level: number;
  heading_path: string[];
  start: number;
  end: number;
  page_start: number | null;
  page_end: number | null;
  sheet: string | null;
  section_type: string;
}

export interface ExtractedText {
  document_id: string;
  version_id: string;
  version_number: number;
  title: string;
  text: string;
  char_count: number;
  token_count: number;
  language: string | null;
  page_count: number | null;
  pages: PageSpan[];
  sections: SectionSpan[];
  warnings: string[];
  sensitive_spans: [string, number, number][];
  metadata: Json;
}

export interface ChunkSetCounts {
  total: number;
  approved: number;
  pending: number;
  edited: number;
  excluded: number;
  embedded: number;
  searchable: number;
  parents: number;
  embedding_coverage_pct: number;
}

export interface ChunkStats {
  strategy?: string;
  chunk_size?: number;
  chunk_overlap?: number;
  original_tokens?: number;
  original_chars?: number;
  total_chunks?: number;
  parent_chunks?: number;
  avg_tokens?: number;
  median_tokens?: number;
  min_tokens?: number;
  max_tokens?: number;
  overlap_chars?: number;
  overlap_pct?: number;
  coverage_pct?: number;
  exact_duplicates?: number;
  near_duplicates?: number;
  duplicate_chunks?: number;
  below_min_chunks?: number;
  over_size_chunks?: number;
  sensitive_chunks?: number;
  embedding_limit_violations?: number;
  histogram?: { from: number; to: number; count: number }[];
  warnings?: string[];
}

export interface ChunkSet {
  id: string;
  document_id: string;
  document_version_id: string;
  status: "draft" | "published" | "superseded" | "discarded";
  strategy: string;
  config: ChunkConfig;
  configuration_id: string | null;
  configuration_name: string | null;
  stats: ChunkStats;
  counts: ChunkSetCounts;
  source_chunk_set_id: string | null;
  created_at: string;
  published_at: string | null;
}

export interface Chunk {
  id: string;
  chunk_set_id: string;
  document_id: string;
  chunk_index: number;
  parent_chunk_id: string | null;
  chunk_role: "standard" | "parent" | "child";
  heading: string | null;
  heading_path: string[];
  content: string;
  original_content: string;
  reviewed_content: string | null;
  context_prefix: string;
  token_count: number;
  char_count: number;
  start_offset: number | null;
  end_offset: number | null;
  source_page: number | null;
  source_page_end: number | null;
  source_section: string | null;
  strategy: string;
  content_checksum: string;
  review_status: "pending" | "edited" | "approved" | "excluded";
  embedding_status: string;
  current_revision_id: string | null;
  published_revision_id: string | null;
  searchable: boolean;
  duplicate_of_chunk_id: string | null;
  duplicate_kind: string | null;
  sensitive_flags: { counts?: Record<string, number>; total?: number };
  metadata: Json;
  approved_at: string | null;
  updated_at: string | null;
  revision_count?: number;
}

export interface PreviewChunk {
  index: number;
  content: string;
  heading_path: string[];
  heading: string | null;
  role: "standard" | "parent" | "child";
  parent_index: number | null;
  start_offset: number | null;
  end_offset: number | null;
  source_page: number | null;
  source_page_end: number | null;
  section: string | null;
  token_count: number;
  char_count: number;
  embed_tokens: number;
  context_prefix: string;
  duplicate_of: number | null;
  duplicate_kind: string | null;
  sensitive: { counts?: Record<string, number>; total?: number };
  metadata: Json;
}

export interface ChunkConfig {
  strategy: string;
  chunk_size: number;
  chunk_overlap: number;
  min_chunk_size: number;
  preserve_headings: boolean;
  preserve_paragraphs: boolean;
  preserve_table_headers: boolean;
  include_document_title: boolean;
  include_section_title: boolean;
  remove_empty: boolean;
  detect_duplicates: boolean;
  near_duplicate_threshold: number;
  parent_chunk_size: number;
  child_chunk_size: number;
  rows_per_chunk: number | null;
  semantic_breakpoint_percentile: number;
}

export interface PreviewResponse {
  document_id: string;
  version_id: string;
  original_chars: number;
  previews: { config: ChunkConfig; configuration_id: string | null; stats: ChunkStats; warnings: string[]; chunks?: PreviewChunk[]; truncated?: boolean }[];
  note: string;
}

export interface Strategy {
  key: string;
  label: string;
  description: string;
  default?: boolean;
  experimental?: boolean;
  requires_embeddings?: boolean;
}

export interface SavedConfig {
  id: string;
  name: string;
  description: string | null;
  kb_id: string | null;
  strategy: string;
  params: Partial<ChunkConfig>;
  is_default: boolean;
  created_at: string;
}

export interface Revision {
  id: string;
  revision_number: number;
  content: string;
  context_prefix: string;
  content_checksum: string;
  token_count: number;
  char_count: number;
  change_type: string;
  reason: string | null;
  created_by_name: string | null;
  created_at: string;
  embedded: boolean | null;
  is_current: boolean;
  is_published: boolean;
}

export type Method = "vector" | "keyword" | "hybrid";

export interface SearchResult {
  rank: number;
  result_id?: string;
  chunk_id: string;
  revision_id: string;
  chunk_set_id: string;
  document_id: string;
  document_title: string;
  original_filename: string | null;
  kb_id: string;
  kb_name: string;
  classification: Classification;
  language: string | null;
  source_type: string;
  chunk_index: number;
  heading: string | null;
  heading_path: string[];
  content: string;
  token_count: number;
  source_page: number | null;
  source_page_end: number | null;
  source_section: string | null;
  start_offset: number | null;
  end_offset: number | null;
  chunk_role: string;
  parent_chunk_id: string | null;
  chunking_strategy: string;
  chunk_size: number | null;
  chunk_overlap: number | null;
  configuration_name: string | null;
  chunk_set_status: string;
  vector_similarity: number | null;
  vector_rank: number | null;
  keyword_score: number | null;
  keyword_rank: number | null;
  hybrid_score: number | null;
  parent_context?: { content: string; heading_path: string[] } | null;
}

export interface SearchResponse {
  run_id: string | null;
  label: string | null;
  method: Method;
  query: string;
  query_language: string;
  results: SearchResult[];
  timings: Record<string, number>;
  embedding_model: { key: string; name: string; revision: string } | null;
  params: Json;
  scope: "published" | "experiment";
  notice: string;
}

export interface CompareResponse {
  compare_group_id: string;
  runs: SearchResponse[];
  overlap_jaccard: number[][];
  labels: string[];
}

export interface ContextPackage {
  prompt_preview: string;
  sources: { number: number; chunk_id: string; document_id: string; title: string; heading: string | null; page: number | null; content: string; tokens: number }[];
  token_count: number;
  budget_tokens: number;
  truncated: boolean;
  llm_connected: boolean;
  note: string;
  method: Method;
  timings: Record<string, number>;
}

export interface EvalMetrics {
  queries?: number;
  precision_at_k?: number | null;
  recall_at_k?: number | null;
  mrr?: number | null;
  ndcg_at_k?: number | null;
  latency_ms_mean?: number | null;
  latency_ms_p95?: number | null;
  queries_without_judgments?: number;
  by_language?: Record<string, EvalMetrics>;
}

export interface EvalRun {
  id: string;
  dataset_id: string;
  method: Method;
  k: number;
  status: string;
  metrics: EvalMetrics;
  index_coverage: Json;
  params: Json;
  started_at: string;
  finished_at: string | null;
  per_query?: {
    query_id: string;
    query: string;
    language: string | null;
    category: string | null;
    latency_ms: number;
    precision_at_k: number;
    recall_at_k: number | null;
    reciprocal_rank: number;
    ndcg_at_k: number | null;
    relevant_retrieved: number;
    relevant_targets: number;
    first_relevant_rank: number | null;
    top_results: { rank: number; document_title: string; heading: string; chunk_id: string }[];
  }[];
}

export interface EvalDataset {
  id: string;
  name: string;
  description: string | null;
  kb_id: string | null;
  is_synthetic: boolean;
  query_count: number;
  created_at: string;
  recent_runs: { id: string; method: string; k: number; status: string; metrics: EvalMetrics; started_at: string }[];
  queries?: { id: string; query_text: string; language: string | null; category: string | null; judgments: { target_type: string; section_match: string | null; grade: number; document_id: string | null; chunk_id: string | null }[] }[];
  runs?: EvalRun[];
}

export interface Connector {
  id: string;
  kb_id: string;
  name: string;
  connector_type: string;
  config: Json;
  secret_ref: string | null;
  permission_mapping: Json;
  default_classification: Classification;
  sync_interval_minutes: number | null;
  enabled: boolean;
  last_sync_at: string | null;
  last_sync_status: string | null;
  created_at: string;
  warning?: string | null;
}

export interface SyncRun {
  id: string;
  job_id: string | null;
  mode: string;
  status: string;
  items_seen: number;
  items_created: number;
  items_updated: number;
  items_unchanged: number;
  items_deleted: number;
  items_failed: number;
  error_message: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface HealthCheck {
  status: "ok" | "error";
  latency_ms?: number;
  error?: string;
  [k: string]: unknown;
}

export interface Stats {
  knowledge_bases: number;
  documents: number;
  extracted_documents: number;
  indexed_documents: number;
  failed_documents: number;
  quarantined_documents: number;
  total_chunks: number;
  approved_chunks: number;
  embedded_chunks: number;
  searchable_chunks: number;
  pending_review: number;
  failed_jobs: number;
  running_jobs: number;
  queued_jobs: number;
  vector_count: number;
  vector_storage_bytes_estimate: number;
  pipeline: { extraction_pct: number; chunking_pct: number; review_pct: number; embedding_coverage_pct: number };
  recent_searches: { id: string; query: string; method: string; result_count: number; latency_ms: number; created_at: string }[];
  recent_documents: { id: string; title: string; status: string; original_filename: string | null; updated_at: string }[];
  health: Record<string, HealthCheck>;
  data_notice: string;
}

export interface MemberRow {
  user_id: string;
  email: string | null;
  display_name: string | null;
  roles: string[];
  clearance: Classification;
  is_active: boolean;
  managed_by_idp: boolean;
  account_type: "local" | "sso";
  username: string | null;
  must_change_password: boolean;
  temporary_password?: string;
  last_login_at: string | null;
  created_at: string;
}

export interface RolesResponse {
  roles: { key: string; name: string; description: string | null; permissions: string[] }[];
  permissions: { key: string; description: string | null }[];
  clearance_levels: Classification[];
  note: string;
}
