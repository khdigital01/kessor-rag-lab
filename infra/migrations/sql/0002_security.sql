-- Row-level security and least-privilege grants.
--
-- Roles (created by infra/postgres/init, never BYPASSRLS):
--   rag_migrator  owns the schema, runs migrations, seeds and backups. Not used at runtime.
--   rag_app       API runtime. Organization isolation AND document-level authorization.
--   rag_worker    Background worker. Organization isolation only (it processes documents
--                 on behalf of the organization, never answers user searches).
--
-- The API sets app.org_id, app.user_id, app.role_ids and app.clearance per transaction.

-- ---------------------------------------------------------------- authorization helpers
-- Effective knowledge base access for the current user: 0 none, 1 read, 2 write, 3 manage.
CREATE OR REPLACE FUNCTION app_kb_access_level(p_kb uuid, p_visibility text) RETURNS integer
  LANGUAGE sql STABLE AS
$$
  SELECT GREATEST(
    CASE WHEN p_visibility = 'organization' THEN 1 ELSE 0 END,
    COALESCE((
      SELECT MAX(CASE p.access_level WHEN 'read' THEN 1 WHEN 'write' THEN 2 WHEN 'manage' THEN 3 ELSE 0 END)
      FROM knowledge_base_permissions p
      WHERE p.kb_id = p_kb
        AND (p.user_id = app_user_id() OR p.role_id = ANY (app_role_ids()))
    ), 0))
$$;

-- A document is readable when: classification <= clearance, the knowledge base is visible
-- (knowledge_bases RLS applies inside this query), and either the user/role is on the
-- document ACL, or the document has no ACL entries and is not 'restricted'.
CREATE OR REPLACE FUNCTION app_document_visible(p_doc uuid, p_kb uuid, p_classification text) RETURNS boolean
  LANGUAGE sql STABLE AS
$$
  SELECT classification_level(p_classification) <= app_clearance()
     AND EXISTS (SELECT 1 FROM knowledge_bases k WHERE k.id = p_kb AND k.deleted_at IS NULL)
     AND (
       EXISTS (SELECT 1 FROM document_acls a
               WHERE a.document_id = p_doc
                 AND (a.user_id = app_user_id() OR a.role_id = ANY (app_role_ids())))
       OR (p_classification <> 'restricted'
           AND NOT EXISTS (SELECT 1 FROM document_acls a2 WHERE a2.document_id = p_doc))
     )
$$;

-- Audit retention runs with the owner's rights; runtime roles cannot UPDATE/DELETE audit rows.
CREATE OR REPLACE FUNCTION purge_audit_events(retention_days integer) RETURNS integer
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS
$$
DECLARE n integer;
BEGIN
  IF retention_days < 90 THEN
    RAISE EXCEPTION 'audit retention must be at least 90 days';
  END IF;
  DELETE FROM audit_events WHERE created_at < now() - make_interval(days => retention_days);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END;
$$;
REVOKE ALL ON FUNCTION purge_audit_events(integer) FROM PUBLIC;

-- ---------------------------------------------------------------- grants
GRANT USAGE ON SCHEMA public TO rag_app, rag_worker;

GRANT SELECT ON roles, permissions, role_permissions, embedding_models, organizations TO rag_app, rag_worker;
GRANT SELECT, INSERT, UPDATE ON users TO rag_app;
GRANT SELECT ON users TO rag_worker;
GRANT SELECT, INSERT, UPDATE, DELETE ON memberships, membership_roles TO rag_app;
GRANT SELECT ON memberships, membership_roles TO rag_worker;

GRANT SELECT, INSERT, UPDATE, DELETE ON
  knowledge_bases, knowledge_base_permissions, chunking_configurations, connectors,
  documents, document_versions, document_acls, document_sections,
  chunk_sets, document_chunks, chunk_revisions, chunk_embeddings,
  ingestion_jobs, embedding_jobs, processing_events, connector_sync_runs,
  evaluation_datasets, evaluation_queries, relevance_judgments, evaluation_runs,
  search_test_runs, search_test_results, system_settings
TO rag_app, rag_worker;

-- Audit log is append-only for runtime roles.
GRANT SELECT, INSERT ON audit_events TO rag_app, rag_worker;
GRANT EXECUTE ON FUNCTION purge_audit_events(integer) TO rag_worker;

-- ---------------------------------------------------------------- enable RLS
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'memberships','membership_roles',
    'knowledge_bases','knowledge_base_permissions','chunking_configurations','connectors',
    'documents','document_versions','document_acls','document_sections',
    'chunk_sets','document_chunks','chunk_revisions','chunk_embeddings',
    'ingestion_jobs','embedding_jobs','processing_events','connector_sync_runs',
    'evaluation_datasets','evaluation_queries','relevance_judgments','evaluation_runs',
    'search_test_runs','search_test_results','audit_events','system_settings']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    -- Worker: strict organization isolation on every tenant table.
    EXECUTE format(
      'CREATE POLICY %I ON %I TO rag_worker USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id())',
      t || '_worker_org', t);
  END LOOP;
END $$;

-- ---------------------------------------------------------------- rag_app: simple org-scoped tables
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'knowledge_base_permissions','chunking_configurations','connectors','document_acls',
    'ingestion_jobs','embedding_jobs','processing_events','connector_sync_runs',
    'evaluation_datasets','evaluation_queries','relevance_judgments','evaluation_runs',
    'search_test_runs','search_test_results','membership_roles']
  LOOP
    EXECUTE format(
      'CREATE POLICY %I ON %I TO rag_app USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id())',
      t || '_app_org', t);
  END LOOP;
END $$;

-- Memberships: own membership rows (needed to resolve the org at sign-in) or the current org.
CREATE POLICY memberships_app ON memberships TO rag_app
  USING (org_id = app_org_id() OR user_id = app_user_id())
  WITH CHECK (org_id = app_org_id() OR user_id = app_user_id());

-- Audit: read within org, insert within org (or org-less sign-in failures).
CREATE POLICY audit_events_app_select ON audit_events FOR SELECT TO rag_app USING (org_id = app_org_id());
CREATE POLICY audit_events_app_insert ON audit_events FOR INSERT TO rag_app
  WITH CHECK (org_id IS NULL OR org_id = app_org_id());

-- System settings: global (org_id NULL) settings are readable; org settings are org-scoped.
CREATE POLICY system_settings_app_select ON system_settings FOR SELECT TO rag_app
  USING (org_id IS NULL OR org_id = app_org_id());
CREATE POLICY system_settings_app_write ON system_settings FOR ALL TO rag_app
  USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());

-- ---------------------------------------------------------------- rag_app: knowledge bases
CREATE POLICY knowledge_bases_app_select ON knowledge_bases FOR SELECT TO rag_app
  USING (org_id = app_org_id() AND app_kb_access_level(id, visibility) >= 1);
CREATE POLICY knowledge_bases_app_insert ON knowledge_bases FOR INSERT TO rag_app
  WITH CHECK (org_id = app_org_id());
CREATE POLICY knowledge_bases_app_update ON knowledge_bases FOR UPDATE TO rag_app
  USING (org_id = app_org_id() AND app_kb_access_level(id, visibility) >= 1)
  WITH CHECK (org_id = app_org_id());
CREATE POLICY knowledge_bases_app_delete ON knowledge_bases FOR DELETE TO rag_app
  USING (org_id = app_org_id() AND app_kb_access_level(id, visibility) >= 3);

-- ---------------------------------------------------------------- rag_app: documents
CREATE POLICY documents_app_select ON documents FOR SELECT TO rag_app
  USING (org_id = app_org_id() AND app_document_visible(id, kb_id, classification));
CREATE POLICY documents_app_insert ON documents FOR INSERT TO rag_app
  WITH CHECK (org_id = app_org_id() AND classification_level(classification) <= app_clearance());
CREATE POLICY documents_app_update ON documents FOR UPDATE TO rag_app
  USING (org_id = app_org_id() AND app_document_visible(id, kb_id, classification))
  WITH CHECK (org_id = app_org_id() AND classification_level(classification) <= app_clearance());
CREATE POLICY documents_app_delete ON documents FOR DELETE TO rag_app
  USING (org_id = app_org_id() AND app_document_visible(id, kb_id, classification));

-- ---------------------------------------------------------------- rag_app: document-derived rows
-- Visible only when the parent document is visible (documents RLS applies in the sub-query),
-- so chunks, revisions and vectors inherit document-level authorization.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'document_versions','document_sections','chunk_sets','document_chunks','chunk_revisions','chunk_embeddings']
  LOOP
    EXECUTE format(
      'CREATE POLICY %I ON %I TO rag_app '
      'USING (org_id = app_org_id() AND EXISTS (SELECT 1 FROM documents d WHERE d.id = %I.document_id)) '
      'WITH CHECK (org_id = app_org_id() AND EXISTS (SELECT 1 FROM documents d WHERE d.id = %I.document_id))',
      t || '_app_document', t, t, t);
  END LOOP;
END $$;
