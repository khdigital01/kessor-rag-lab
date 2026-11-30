-- AskBase: initial schema.
-- UUID primary keys, UTC timestamptz, organization ownership on every tenant table,
-- composite (id, org_id) foreign keys so a child row can never point at another tenant's parent.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- ---------------------------------------------------------------- context helpers
CREATE OR REPLACE FUNCTION app_org_id() RETURNS uuid
  LANGUAGE sql STABLE PARALLEL SAFE AS
$$ SELECT NULLIF(current_setting('app.org_id', true), '')::uuid $$;

CREATE OR REPLACE FUNCTION app_user_id() RETURNS uuid
  LANGUAGE sql STABLE PARALLEL SAFE AS
$$ SELECT NULLIF(current_setting('app.user_id', true), '')::uuid $$;

CREATE OR REPLACE FUNCTION app_role_ids() RETURNS uuid[]
  LANGUAGE sql STABLE PARALLEL SAFE AS
$$ SELECT COALESCE(string_to_array(NULLIF(current_setting('app.role_ids', true), ''), ',')::uuid[], '{}'::uuid[]) $$;

CREATE OR REPLACE FUNCTION app_clearance() RETURNS integer
  LANGUAGE sql STABLE PARALLEL SAFE AS
$$ SELECT COALESCE(NULLIF(current_setting('app.clearance', true), '')::integer, -1) $$;

CREATE OR REPLACE FUNCTION classification_level(c text) RETURNS integer
  LANGUAGE sql IMMUTABLE PARALLEL SAFE AS
$$ SELECT CASE c WHEN 'public' THEN 0 WHEN 'internal' THEN 1 WHEN 'confidential' THEN 2 WHEN 'restricted' THEN 3 ELSE 99 END $$;

-- ---------------------------------------------------------------- identity
CREATE TABLE organizations (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug        text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]{1,62}$'),
  name        text NOT NULL,
  settings    jsonb NOT NULL DEFAULT '{}',
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  oidc_subject   text NOT NULL UNIQUE,
  email          text,
  display_name   text,
  is_active      boolean NOT NULL DEFAULT true,
  last_login_at  timestamptz,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE roles (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  key         text NOT NULL UNIQUE,
  name        text NOT NULL,
  description text,
  is_system   boolean NOT NULL DEFAULT true,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE permissions (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  key         text NOT NULL UNIQUE,
  description text
);

CREATE TABLE role_permissions (
  role_id       uuid NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
  permission_id uuid NOT NULL REFERENCES permissions(id) ON DELETE CASCADE,
  PRIMARY KEY (role_id, permission_id)
);

CREATE TABLE memberships (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  clearance       text NOT NULL DEFAULT 'internal' CHECK (clearance IN ('public','internal','confidential','restricted')),
  is_active       boolean NOT NULL DEFAULT true,
  managed_by_idp  boolean NOT NULL DEFAULT true,
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, user_id),
  UNIQUE (id, org_id)
);

CREATE TABLE membership_roles (
  membership_id uuid NOT NULL,
  org_id        uuid NOT NULL,
  role_id       uuid NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
  created_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (membership_id, role_id),
  FOREIGN KEY (membership_id, org_id) REFERENCES memberships(id, org_id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------- knowledge bases
CREATE TABLE knowledge_bases (
  id                          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id                      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  name                        text NOT NULL,
  slug                        text NOT NULL,
  description                 text,
  default_classification      text NOT NULL DEFAULT 'internal'
                                CHECK (default_classification IN ('public','internal','confidential','restricted')),
  visibility                  text NOT NULL DEFAULT 'organization' CHECK (visibility IN ('organization','restricted')),
  auto_publish                boolean NOT NULL DEFAULT false,
  default_chunking_config_id  uuid,
  language                    text,
  settings                    jsonb NOT NULL DEFAULT '{}',
  created_by                  uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at                  timestamptz NOT NULL DEFAULT now(),
  updated_at                  timestamptz NOT NULL DEFAULT now(),
  deleted_at                  timestamptz,
  UNIQUE (id, org_id)
);
CREATE UNIQUE INDEX knowledge_bases_org_slug ON knowledge_bases (org_id, slug) WHERE deleted_at IS NULL;

CREATE TABLE knowledge_base_permissions (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id          uuid NOT NULL,
  kb_id           uuid NOT NULL,
  principal_type  text NOT NULL CHECK (principal_type IN ('user','role')),
  user_id         uuid REFERENCES users(id) ON DELETE CASCADE,
  role_id         uuid REFERENCES roles(id) ON DELETE CASCADE,
  access_level    text NOT NULL CHECK (access_level IN ('read','write','manage')),
  created_by      uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (kb_id, org_id) REFERENCES knowledge_bases(id, org_id) ON DELETE CASCADE,
  CHECK ((principal_type = 'user' AND user_id IS NOT NULL AND role_id IS NULL)
      OR (principal_type = 'role' AND role_id IS NOT NULL AND user_id IS NULL))
);
CREATE INDEX knowledge_base_permissions_kb ON knowledge_base_permissions (kb_id);

-- ---------------------------------------------------------------- models and configurations
CREATE TABLE embedding_models (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  key              text NOT NULL UNIQUE,
  provider         text NOT NULL DEFAULT 'local' CHECK (provider = 'local'),
  model_name       text NOT NULL,
  revision         text NOT NULL,
  dimension        integer NOT NULL CHECK (dimension > 0),
  normalization    text NOT NULL DEFAULT 'l2',
  distance_metric  text NOT NULL DEFAULT 'cosine',
  max_tokens       integer NOT NULL,
  pooling          text,
  is_active        boolean NOT NULL DEFAULT true,
  vector_column    text NOT NULL DEFAULT 'embedding',
  created_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (model_name, revision)
);

CREATE TABLE chunking_configurations (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id       uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  kb_id        uuid,
  name         text NOT NULL,
  description  text,
  strategy     text NOT NULL,
  params       jsonb NOT NULL DEFAULT '{}',
  tokenizer    text NOT NULL DEFAULT 'bge-m3',
  is_default   boolean NOT NULL DEFAULT false,
  created_by   uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, org_id),
  FOREIGN KEY (kb_id, org_id) REFERENCES knowledge_bases(id, org_id) ON DELETE CASCADE
);
ALTER TABLE knowledge_bases
  ADD CONSTRAINT knowledge_bases_default_config_fk
  FOREIGN KEY (default_chunking_config_id) REFERENCES chunking_configurations(id) ON DELETE SET NULL;

-- ---------------------------------------------------------------- connectors
CREATE TABLE connectors (
  id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id                  uuid NOT NULL,
  kb_id                   uuid NOT NULL,
  name                    text NOT NULL,
  connector_type          text NOT NULL CHECK (connector_type IN ('external_kb','ticket_system','s3','website','rest_api','database','fixture')),
  config                  jsonb NOT NULL DEFAULT '{}',
  secret_ref              text,
  permission_mapping      jsonb NOT NULL DEFAULT '{}',
  default_classification  text NOT NULL DEFAULT 'internal'
                            CHECK (default_classification IN ('public','internal','confidential','restricted')),
  sync_interval_minutes   integer CHECK (sync_interval_minutes IS NULL OR sync_interval_minutes >= 5),
  enabled                 boolean NOT NULL DEFAULT true,
  sync_cursor             jsonb NOT NULL DEFAULT '{}',
  last_sync_at            timestamptz,
  last_sync_status        text,
  created_by              uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at              timestamptz NOT NULL DEFAULT now(),
  updated_at              timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, org_id),
  FOREIGN KEY (kb_id, org_id) REFERENCES knowledge_bases(id, org_id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------- documents
CREATE TABLE documents (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id              uuid NOT NULL,
  kb_id               uuid NOT NULL,
  title               text NOT NULL,
  source_type         text NOT NULL CHECK (source_type IN ('upload','manual','ticket_import','connector')),
  original_filename   text,
  mime_type           text,
  file_size           bigint,
  source_uri          text,
  source_external_id  text,
  connector_id        uuid REFERENCES connectors(id) ON DELETE SET NULL,
  storage_key         text,
  sha256              text,
  language            text,
  classification      text NOT NULL DEFAULT 'internal'
                        CHECK (classification IN ('public','internal','confidential','restricted')),
  status              text NOT NULL DEFAULT 'uploaded' CHECK (status IN (
                        'uploaded','scanning','extracting','extracted','chunking','review_required',
                        'approved','embedding','indexed','failed','quarantined','archived')),
  status_detail       text,
  progress            integer NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
  active_version_id   uuid,
  latest_version_id   uuid,
  sensitive_flags     jsonb NOT NULL DEFAULT '{}',
  metadata            jsonb NOT NULL DEFAULT '{}',
  created_by          uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  deleted_at          timestamptz,
  purged_at           timestamptz,
  UNIQUE (id, org_id),
  FOREIGN KEY (kb_id, org_id) REFERENCES knowledge_bases(id, org_id)
);
CREATE INDEX documents_org_kb ON documents (org_id, kb_id) WHERE deleted_at IS NULL;
CREATE INDEX documents_kb_sha ON documents (kb_id, sha256);
CREATE UNIQUE INDEX documents_connector_item ON documents (connector_id, source_external_id)
  WHERE connector_id IS NOT NULL AND deleted_at IS NULL;

CREATE TABLE document_versions (
  id                       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id                   uuid NOT NULL,
  document_id              uuid NOT NULL,
  version_number           integer NOT NULL CHECK (version_number > 0),
  storage_key              text,
  quarantine_key           text,
  sha256                   text NOT NULL,
  file_size                bigint,
  mime_type                text,
  original_filename        text,
  status                   text NOT NULL DEFAULT 'uploaded',
  status_detail            text,
  extracted_text           text,
  extraction_artifact_key  text,
  extraction_metadata      jsonb NOT NULL DEFAULT '{}',
  page_count               integer,
  language                 text,
  char_count               integer,
  token_count              integer,
  scan_result              jsonb NOT NULL DEFAULT '{}',
  created_by               uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at               timestamptz NOT NULL DEFAULT now(),
  extracted_at             timestamptz,
  UNIQUE (document_id, version_number),
  UNIQUE (id, org_id),
  FOREIGN KEY (document_id, org_id) REFERENCES documents(id, org_id) ON DELETE CASCADE
);
ALTER TABLE documents
  ADD CONSTRAINT documents_active_version_fk FOREIGN KEY (active_version_id)
    REFERENCES document_versions(id) ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT documents_latest_version_fk FOREIGN KEY (latest_version_id)
    REFERENCES document_versions(id) ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE document_acls (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id          uuid NOT NULL,
  document_id     uuid NOT NULL,
  principal_type  text NOT NULL CHECK (principal_type IN ('user','role')),
  user_id         uuid REFERENCES users(id) ON DELETE CASCADE,
  role_id         uuid REFERENCES roles(id) ON DELETE CASCADE,
  access          text NOT NULL DEFAULT 'read' CHECK (access IN ('read','write')),
  created_by      uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (document_id, org_id) REFERENCES documents(id, org_id) ON DELETE CASCADE,
  CHECK ((principal_type = 'user' AND user_id IS NOT NULL AND role_id IS NULL)
      OR (principal_type = 'role' AND role_id IS NOT NULL AND user_id IS NULL))
);
CREATE INDEX document_acls_document ON document_acls (document_id);

CREATE TABLE document_sections (
  id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id               uuid NOT NULL,
  document_id          uuid NOT NULL,
  document_version_id  uuid NOT NULL,
  ordinal              integer NOT NULL,
  level                integer NOT NULL DEFAULT 0,
  heading              text,
  heading_path         text[] NOT NULL DEFAULT '{}',
  section_type         text NOT NULL DEFAULT 'section',
  start_offset         integer NOT NULL,
  end_offset           integer NOT NULL,
  page_start           integer,
  page_end             integer,
  sheet_name           text,
  metadata             jsonb NOT NULL DEFAULT '{}',
  created_at           timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (document_version_id, org_id) REFERENCES document_versions(id, org_id) ON DELETE CASCADE
);
CREATE INDEX document_sections_version ON document_sections (document_version_id, ordinal);

-- ---------------------------------------------------------------- chunks
CREATE TABLE chunk_sets (
  id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id                uuid NOT NULL,
  kb_id                 uuid NOT NULL,
  document_id           uuid NOT NULL,
  document_version_id   uuid NOT NULL,
  configuration_id      uuid REFERENCES chunking_configurations(id) ON DELETE SET NULL,
  config_snapshot       jsonb NOT NULL,
  strategy              text NOT NULL,
  status                text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published','superseded','discarded')),
  stats                 jsonb NOT NULL DEFAULT '{}',
  source_chunk_set_id   uuid REFERENCES chunk_sets(id) ON DELETE SET NULL,
  created_by            uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now(),
  published_at          timestamptz,
  published_by          uuid REFERENCES users(id) ON DELETE SET NULL,
  UNIQUE (id, org_id),
  FOREIGN KEY (document_version_id, org_id) REFERENCES document_versions(id, org_id) ON DELETE CASCADE
);
-- At most one searchable chunk set per document.
CREATE UNIQUE INDEX chunk_sets_one_published ON chunk_sets (document_id) WHERE status = 'published';
CREATE INDEX chunk_sets_document ON chunk_sets (document_id, created_at DESC);

CREATE TABLE document_chunks (
  id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id                  uuid NOT NULL,
  kb_id                   uuid NOT NULL,
  document_id             uuid NOT NULL,
  document_version_id     uuid NOT NULL,
  chunk_set_id            uuid NOT NULL,
  chunk_index             integer NOT NULL,
  parent_chunk_id         uuid REFERENCES document_chunks(id) ON DELETE SET NULL,
  chunk_role              text NOT NULL DEFAULT 'standard' CHECK (chunk_role IN ('standard','parent','child')),
  heading                 text,
  heading_path            text[] NOT NULL DEFAULT '{}',
  original_content        text NOT NULL,
  reviewed_content        text,
  context_prefix          text NOT NULL DEFAULT '',
  token_count             integer NOT NULL,
  char_count              integer NOT NULL,
  start_offset            integer,
  end_offset              integer,
  source_page             integer,
  source_page_end         integer,
  source_section          text,
  strategy                text NOT NULL,
  configuration_id        uuid REFERENCES chunking_configurations(id) ON DELETE SET NULL,
  content_checksum        text NOT NULL,
  review_status           text NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','edited','approved','excluded')),
  embedding_status        text NOT NULL DEFAULT 'not_embedded'
                            CHECK (embedding_status IN ('not_embedded','queued','embedded','stale','failed','not_required')),
  current_revision_id     uuid,
  published_revision_id   uuid,
  duplicate_of_chunk_id   uuid REFERENCES document_chunks(id) ON DELETE SET NULL,
  duplicate_kind          text,
  sensitive_flags         jsonb NOT NULL DEFAULT '{}',
  metadata                jsonb NOT NULL DEFAULT '{}',
  approved_by             uuid REFERENCES users(id) ON DELETE SET NULL,
  approved_at             timestamptz,
  created_at              timestamptz NOT NULL DEFAULT now(),
  updated_at              timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, org_id),
  FOREIGN KEY (chunk_set_id, org_id) REFERENCES chunk_sets(id, org_id) ON DELETE CASCADE
);
CREATE INDEX document_chunks_set ON document_chunks (chunk_set_id, chunk_index);
CREATE INDEX document_chunks_document ON document_chunks (document_id);
CREATE INDEX document_chunks_published ON document_chunks (published_revision_id) WHERE published_revision_id IS NOT NULL;

CREATE TABLE chunk_revisions (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id            uuid NOT NULL,
  document_id       uuid NOT NULL,
  chunk_id          uuid NOT NULL,
  revision_number   integer NOT NULL,
  content           text NOT NULL CHECK (length(btrim(content)) > 0),
  context_prefix    text NOT NULL DEFAULT '',
  heading           text,
  content_checksum  text NOT NULL,
  token_count       integer NOT NULL,
  char_count        integer NOT NULL,
  change_type       text NOT NULL CHECK (change_type IN ('generated','edit','split','merge','restore','clone')),
  reason            text,
  -- Hashed Khmer grapheme-cluster bigrams and exact technical tokens (see packages/shared/text.py).
  keyword_aux       text NOT NULL DEFAULT '',
  search_tsv        tsvector GENERATED ALWAYS AS (
                      setweight(to_tsvector('english'::regconfig, coalesce(heading, '')), 'A') ||
                      setweight(to_tsvector('english'::regconfig, content), 'B') ||
                      setweight(to_tsvector('simple'::regconfig, keyword_aux), 'C')
                    ) STORED,
  created_by        uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (chunk_id, revision_number),
  UNIQUE (id, org_id),
  FOREIGN KEY (chunk_id, org_id) REFERENCES document_chunks(id, org_id) ON DELETE CASCADE
);
CREATE INDEX chunk_revisions_tsv ON chunk_revisions USING gin (search_tsv);
CREATE INDEX chunk_revisions_trgm ON chunk_revisions USING gin (content gin_trgm_ops);
CREATE INDEX chunk_revisions_chunk ON chunk_revisions (chunk_id, revision_number DESC);

ALTER TABLE document_chunks
  ADD CONSTRAINT document_chunks_current_revision_fk FOREIGN KEY (current_revision_id)
    REFERENCES chunk_revisions(id) ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT document_chunks_published_revision_fk FOREIGN KEY (published_revision_id)
    REFERENCES chunk_revisions(id) ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED;

-- ---------------------------------------------------------------- embeddings
CREATE TABLE chunk_embeddings (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id            uuid NOT NULL,
  document_id       uuid NOT NULL,
  chunk_id          uuid NOT NULL,
  revision_id       uuid NOT NULL,
  model_id          uuid NOT NULL REFERENCES embedding_models(id),
  model_revision    text NOT NULL,
  dimension         integer NOT NULL CHECK (dimension = 1024),
  normalization     text NOT NULL,
  content_checksum  text NOT NULL,
  embedding         vector(1024) NOT NULL,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (revision_id, model_id),
  FOREIGN KEY (revision_id, org_id) REFERENCES chunk_revisions(id, org_id) ON DELETE CASCADE,
  FOREIGN KEY (chunk_id, org_id) REFERENCES document_chunks(id, org_id) ON DELETE CASCADE
);
CREATE INDEX chunk_embeddings_hnsw_cosine ON chunk_embeddings
  USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
CREATE INDEX chunk_embeddings_chunk ON chunk_embeddings (chunk_id);
CREATE INDEX chunk_embeddings_reuse ON chunk_embeddings (org_id, model_id, content_checksum);

-- ---------------------------------------------------------------- processing
CREATE TABLE ingestion_jobs (
  id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id               uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  job_type             text NOT NULL CHECK (job_type IN ('ingest','extract','chunk','embed','publish','connector_sync','purge','reindex')),
  document_id          uuid REFERENCES documents(id) ON DELETE SET NULL,
  document_version_id  uuid REFERENCES document_versions(id) ON DELETE SET NULL,
  chunk_set_id         uuid REFERENCES chunk_sets(id) ON DELETE SET NULL,
  connector_id         uuid REFERENCES connectors(id) ON DELETE SET NULL,
  status               text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','failed','cancelled')),
  stage                text,
  progress             integer NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
  attempts             integer NOT NULL DEFAULT 0,
  max_attempts         integer NOT NULL DEFAULT 3,
  cancel_requested     boolean NOT NULL DEFAULT false,
  celery_task_id       text,
  error_code           text,
  error_message        text,
  params               jsonb NOT NULL DEFAULT '{}',
  result               jsonb NOT NULL DEFAULT '{}',
  created_by           uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at           timestamptz NOT NULL DEFAULT now(),
  started_at           timestamptz,
  finished_at          timestamptz,
  updated_at           timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, org_id)
);
CREATE INDEX ingestion_jobs_org_created ON ingestion_jobs (org_id, created_at DESC);
CREATE INDEX ingestion_jobs_document ON ingestion_jobs (document_id);
CREATE INDEX ingestion_jobs_status ON ingestion_jobs (status) WHERE status IN ('queued','running');

CREATE TABLE embedding_jobs (
  id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id               uuid NOT NULL,
  job_id               uuid NOT NULL,
  document_id          uuid REFERENCES documents(id) ON DELETE SET NULL,
  chunk_set_id         uuid REFERENCES chunk_sets(id) ON DELETE SET NULL,
  model_id             uuid NOT NULL REFERENCES embedding_models(id),
  status               text NOT NULL DEFAULT 'queued',
  total_chunks         integer NOT NULL DEFAULT 0,
  embedded_chunks      integer NOT NULL DEFAULT 0,
  reused_chunks        integer NOT NULL DEFAULT 0,
  failed_chunks        integer NOT NULL DEFAULT 0,
  batch_size           integer NOT NULL DEFAULT 16,
  publish_on_complete  boolean NOT NULL DEFAULT false,
  duration_ms          integer,
  error_message        text,
  created_by           uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at           timestamptz NOT NULL DEFAULT now(),
  started_at           timestamptz,
  finished_at          timestamptz,
  FOREIGN KEY (job_id, org_id) REFERENCES ingestion_jobs(id, org_id) ON DELETE CASCADE
);
CREATE INDEX embedding_jobs_org_created ON embedding_jobs (org_id, created_at DESC);

CREATE TABLE processing_events (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id       uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  job_id       uuid REFERENCES ingestion_jobs(id) ON DELETE CASCADE,
  document_id  uuid REFERENCES documents(id) ON DELETE SET NULL,
  level        text NOT NULL DEFAULT 'info' CHECK (level IN ('debug','info','warning','error')),
  stage        text,
  message      text NOT NULL,
  data         jsonb NOT NULL DEFAULT '{}',
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX processing_events_job ON processing_events (job_id, created_at);
CREATE INDEX processing_events_document ON processing_events (document_id, created_at);

CREATE TABLE connector_sync_runs (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id           uuid NOT NULL,
  connector_id     uuid NOT NULL,
  job_id           uuid REFERENCES ingestion_jobs(id) ON DELETE SET NULL,
  mode             text NOT NULL CHECK (mode IN ('full','incremental')),
  status           text NOT NULL DEFAULT 'running' CHECK (status IN ('running','succeeded','failed','cancelled')),
  items_seen       integer NOT NULL DEFAULT 0,
  items_created    integer NOT NULL DEFAULT 0,
  items_updated    integer NOT NULL DEFAULT 0,
  items_unchanged  integer NOT NULL DEFAULT 0,
  items_deleted    integer NOT NULL DEFAULT 0,
  items_failed     integer NOT NULL DEFAULT 0,
  error_message    text,
  details          jsonb NOT NULL DEFAULT '{}',
  triggered_by     uuid REFERENCES users(id) ON DELETE SET NULL,
  started_at       timestamptz NOT NULL DEFAULT now(),
  finished_at      timestamptz,
  FOREIGN KEY (connector_id, org_id) REFERENCES connectors(id, org_id) ON DELETE CASCADE
);
CREATE INDEX connector_sync_runs_connector ON connector_sync_runs (connector_id, started_at DESC);

-- ---------------------------------------------------------------- evaluation
CREATE TABLE evaluation_datasets (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id        uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  kb_id         uuid,
  name          text NOT NULL,
  description   text,
  is_synthetic  boolean NOT NULL DEFAULT false,
  created_by    uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, org_id),
  UNIQUE (org_id, name),
  FOREIGN KEY (kb_id, org_id) REFERENCES knowledge_bases(id, org_id) ON DELETE SET NULL (kb_id)
);

CREATE TABLE evaluation_queries (
  id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id                 uuid NOT NULL,
  dataset_id             uuid NOT NULL,
  query_text             text NOT NULL CHECK (length(btrim(query_text)) > 0),
  language               text,
  category               text,
  expected_document_ids  uuid[] NOT NULL DEFAULT '{}',
  expected_chunk_ids     uuid[] NOT NULL DEFAULT '{}',
  notes                  text,
  created_by             uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at             timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, org_id),
  FOREIGN KEY (dataset_id, org_id) REFERENCES evaluation_datasets(id, org_id) ON DELETE CASCADE
);

CREATE TABLE relevance_judgments (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL,
  query_id       uuid NOT NULL,
  target_type    text NOT NULL CHECK (target_type IN ('chunk','document','section')),
  chunk_id       uuid,
  document_id    uuid,
  section_match  text,
  grade          integer NOT NULL CHECK (grade BETWEEN 0 AND 3),
  source         text NOT NULL DEFAULT 'manual' CHECK (source IN ('manual','search_feedback','synthetic')),
  judged_by      uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (query_id, org_id) REFERENCES evaluation_queries(id, org_id) ON DELETE CASCADE,
  CHECK ((target_type = 'chunk' AND chunk_id IS NOT NULL)
      OR (target_type = 'document' AND document_id IS NOT NULL)
      OR (target_type = 'section' AND document_id IS NOT NULL AND section_match IS NOT NULL))
);
CREATE INDEX relevance_judgments_query ON relevance_judgments (query_id);

CREATE TABLE evaluation_runs (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id          uuid NOT NULL,
  dataset_id      uuid NOT NULL,
  method          text NOT NULL CHECK (method IN ('vector','keyword','hybrid')),
  params          jsonb NOT NULL DEFAULT '{}',
  k               integer NOT NULL CHECK (k BETWEEN 1 AND 100),
  status          text NOT NULL DEFAULT 'running' CHECK (status IN ('running','succeeded','failed')),
  metrics         jsonb NOT NULL DEFAULT '{}',
  per_query       jsonb NOT NULL DEFAULT '[]',
  index_coverage  jsonb NOT NULL DEFAULT '{}',
  error_message   text,
  created_by      uuid REFERENCES users(id) ON DELETE SET NULL,
  started_at      timestamptz NOT NULL DEFAULT now(),
  finished_at     timestamptz,
  UNIQUE (id, org_id),
  FOREIGN KEY (dataset_id, org_id) REFERENCES evaluation_datasets(id, org_id) ON DELETE CASCADE
);

CREATE TABLE search_test_runs (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id              uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  user_id             uuid REFERENCES users(id) ON DELETE SET NULL,
  query_text          text NOT NULL,
  query_language      text,
  method              text NOT NULL,
  params              jsonb NOT NULL DEFAULT '{}',
  filters             jsonb NOT NULL DEFAULT '{}',
  result_count        integer NOT NULL DEFAULT 0,
  latency_ms          double precision,
  timings             jsonb NOT NULL DEFAULT '{}',
  embedding_model_id  uuid REFERENCES embedding_models(id),
  compare_group_id    uuid,
  evaluation_run_id   uuid REFERENCES evaluation_runs(id) ON DELETE CASCADE,
  created_at          timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, org_id)
);
CREATE INDEX search_test_runs_org_created ON search_test_runs (org_id, created_at DESC);

CREATE TABLE search_test_results (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id          uuid NOT NULL,
  run_id          uuid NOT NULL,
  rank            integer NOT NULL,
  chunk_id        uuid,
  revision_id     uuid,
  document_id     uuid,
  chunk_set_id    uuid,
  vector_score    double precision,
  keyword_score   double precision,
  hybrid_score    double precision,
  feedback        text CHECK (feedback IN ('relevant','irrelevant')),
  feedback_by     uuid REFERENCES users(id) ON DELETE SET NULL,
  feedback_at     timestamptz,
  created_at      timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (run_id, org_id) REFERENCES search_test_runs(id, org_id) ON DELETE CASCADE
);
CREATE INDEX search_test_results_run ON search_test_results (run_id, rank);

-- ---------------------------------------------------------------- administration
CREATE TABLE audit_events (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid REFERENCES organizations(id) ON DELETE CASCADE,
  actor_user_id  uuid REFERENCES users(id) ON DELETE SET NULL,
  actor_type     text NOT NULL DEFAULT 'user' CHECK (actor_type IN ('user','system','worker')),
  action         text NOT NULL,
  resource_type  text,
  resource_id    text,
  outcome        text NOT NULL DEFAULT 'success' CHECK (outcome IN ('success','denied','failure')),
  ip             inet,
  user_agent     text,
  request_id     text,
  details        jsonb NOT NULL DEFAULT '{}',
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_events_org_created ON audit_events (org_id, created_at DESC);
CREATE INDEX audit_events_action ON audit_events (action, created_at DESC);

CREATE TABLE system_settings (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid REFERENCES organizations(id) ON DELETE CASCADE,
  key         text NOT NULL,
  value       jsonb NOT NULL DEFAULT '{}',
  updated_by  uuid REFERENCES users(id) ON DELETE SET NULL,
  updated_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE NULLS NOT DISTINCT (org_id, key)
);
