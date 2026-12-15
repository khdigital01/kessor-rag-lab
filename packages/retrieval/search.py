"""Search queries. All queries run inside a tenant session, so PostgreSQL row-level security
filters organizations, knowledge bases, classifications and document ACLs before any result
is returned. Scores are similarity/ranking signals, not probabilities of correctness.

Searchability rule (default "published" scope):
  * the chunk set is published and belongs to the document's active version,
  * the chunk has a published revision (approved and embedded; cleared on exclusion),
  * the embedding was computed from exactly that revision (content checksum match)
    with the requested embedding model,
  * the document is not deleted, and parent chunks are never ranked directly.
"""
from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from shared.identifiers import query_identifiers
from shared.text import query_keyword_aux

from .rrf import fuse

RESULT_COLUMNS = """
  c.id AS chunk_id, r.id AS revision_id, c.chunk_set_id, c.document_id, c.document_version_id,
  d.title AS document_title, d.original_filename, d.source_type, d.classification, d.language,
  d.kb_id, k.name AS kb_name, c.chunk_index, c.chunk_role, c.parent_chunk_id,
  c.heading, c.heading_path, r.content, r.context_prefix, r.token_count,
  c.source_page, c.source_page_end, c.source_section, c.start_offset, c.end_offset,
  c.strategy, s.configuration_id, s.status AS chunk_set_status, s.config_snapshot,
  cc.name AS configuration_name, c.metadata AS chunk_metadata
"""

BASE_JOINS = """
  JOIN document_chunks c ON c.id = {chunk_ref}
  JOIN chunk_sets s ON s.id = c.chunk_set_id
  JOIN documents d ON d.id = c.document_id
  JOIN knowledge_bases k ON k.id = d.kb_id
  LEFT JOIN chunking_configurations cc ON cc.id = s.configuration_id
"""


@dataclass
class SearchFilters:
    kb_ids: list[uuid.UUID] = field(default_factory=list)
    document_ids: list[uuid.UUID] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    classifications: list[str] = field(default_factory=list)
    source_types: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    chunk_set_ids: list[uuid.UUID] = field(default_factory=list)  # experiment scope


@dataclass
class SearchParams:
    top_k: int = 10
    vector_candidates: int = 30
    keyword_candidates: int = 30
    rrf_k: int = 60
    min_similarity: float | None = None
    ef_search: int = 100
    vector_weight: float = 1.0
    keyword_weight: float = 1.0


def _scope_and_filters(f: SearchFilters, params: dict[str, Any]) -> str:
    clauses = ["d.deleted_at IS NULL", "c.chunk_role <> 'parent'"]
    if f.chunk_set_ids:
        # Experiment scope: approved current revisions of explicitly selected chunk sets.
        clauses += ["s.id = ANY(:chunk_set_ids)", "c.review_status = 'approved'", "r.id = c.current_revision_id",
                    "s.status <> 'discarded'"]
        params["chunk_set_ids"] = f.chunk_set_ids
    else:
        clauses += ["s.status = 'published'", "d.active_version_id = c.document_version_id",
                    "r.id = c.published_revision_id"]
    if f.kb_ids:
        clauses.append("d.kb_id = ANY(:kb_ids)")
        params["kb_ids"] = f.kb_ids
    if f.document_ids:
        clauses.append("d.id = ANY(:document_ids)")
        params["document_ids"] = f.document_ids
    if f.languages:
        clauses.append("d.language = ANY(:languages)")
        params["languages"] = f.languages
    if f.classifications:
        clauses.append("d.classification = ANY(:classifications)")
        params["classifications"] = f.classifications
    if f.source_types:
        clauses.append("d.source_type = ANY(:source_types)")
        params["source_types"] = f.source_types
    if f.metadata:
        import json

        clauses.append("d.metadata @> CAST(:metadata AS jsonb)")
        params["metadata"] = json.dumps(f.metadata)
    return " AND ".join(clauses)


def _row(r: Any) -> dict[str, Any]:
    m = dict(r._mapping)
    snap = m.pop("config_snapshot", None) or {}
    m["chunk_size"] = snap.get("chunk_size")
    m["chunk_overlap"] = snap.get("chunk_overlap")
    return m


def vector_search(session: Session, query_vector: list[float], model_id: uuid.UUID, filters: SearchFilters,
                  limit: int, params: SearchParams) -> tuple[list[dict[str, Any]], float]:
    t0 = time.perf_counter()
    session.execute(text("SELECT set_config('hnsw.ef_search', :v, true)"), {"v": str(max(params.ef_search, limit))})
    session.execute(text("SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true)"))
    p: dict[str, Any] = {"qvec": "[" + ",".join(f"{x:.7f}" for x in query_vector) + "]", "model_id": model_id, "limit": limit}
    where = _scope_and_filters(filters, p)
    sql = f"""
      WITH cand AS MATERIALIZED (
        SELECT e.chunk_id, e.revision_id, (e.embedding <=> CAST(:qvec AS vector(1024))) AS distance
        FROM chunk_embeddings e
        JOIN chunk_revisions r ON r.id = e.revision_id AND r.content_checksum = e.content_checksum
        {BASE_JOINS.format(chunk_ref='e.chunk_id')}
        WHERE e.model_id = :model_id AND {where}
        ORDER BY e.embedding <=> CAST(:qvec AS vector(1024))
        LIMIT :limit
      )
      SELECT {RESULT_COLUMNS}, 1 - cand.distance AS vector_similarity, cand.distance AS vector_distance
      FROM cand
      JOIN chunk_revisions r ON r.id = cand.revision_id
      {BASE_JOINS.format(chunk_ref='cand.chunk_id')}
      ORDER BY cand.distance ASC, cand.chunk_id ASC
    """
    rows = [_row(r) for r in session.execute(text(sql), p)]
    if params.min_similarity is not None:
        rows = [r for r in rows if r["vector_similarity"] >= params.min_similarity]
    for i, r in enumerate(rows, start=1):
        r["vector_rank"] = i
    return rows, (time.perf_counter() - t0) * 1000


KEYWORD_SCORE_TYPE = (
    "PostgreSQL ts_rank_cd (cover density, normalization 32) + exact-identifier boost. "
    "A lexical ranking signal, not BM25 and not a probability."
)


def keyword_search(session: Session, query: str, filters: SearchFilters, limit: int,
                   exact_boost: float = 1.0) -> tuple[list[dict[str, Any]], float]:
    """Full-text search plus exact identifier matching.

    keyword_score = ts_rank_cd(search_tsv, query, 32) + exact_boost * (number of query
    identifiers found in the chunk). Identifiers (CVE IDs, IPs, hashes, versions, packages,
    error codes, ...) are compared by equality against chunk_revisions.identifiers, so
    `10.0.0.1` never matches `10.0.0.10`.
    """
    t0 = time.perf_counter()
    idents = query_identifiers(query)
    ident_keys = [i.key for i in idents]
    p: dict[str, Any] = {"qtext": query, "qaux": query_keyword_aux(query), "limit": limit, "idents": ident_keys,
                         "boost": float(exact_boost)}
    where = _scope_and_filters(filters, p)
    has_idents = "true" if ident_keys else "false"
    sql = f"""
      WITH tq AS (
        SELECT NULLIF(replace(plainto_tsquery('english', :qtext)::text, ' & ', ' | '), '')::tsquery AS en,
               NULLIF(replace(plainto_tsquery('simple', :qaux)::text, ' & ', ' | '), '')::tsquery AS aux
      ), q AS (
        SELECT CASE WHEN en IS NULL THEN aux WHEN aux IS NULL THEN en ELSE en || aux END AS query FROM tq
      ), m AS (
        SELECT r.id AS rid,
               COALESCE(ts_rank_cd(r.search_tsv, q.query, 32), 0) AS fts_rank,
               ARRAY(SELECT unnest(r.identifiers) INTERSECT SELECT unnest(CAST(:idents AS text[]))) AS matched
        FROM q CROSS JOIN chunk_revisions r
        WHERE (r.search_tsv @@ q.query OR ({has_idents} AND r.identifiers && CAST(:idents AS text[])))
      )
      SELECT {RESULT_COLUMNS}, m.fts_rank, m.matched AS matched_identifiers,
             (m.fts_rank + :boost * cardinality(m.matched)) AS keyword_score
      FROM m
      JOIN chunk_revisions r ON r.id = m.rid
      {BASE_JOINS.format(chunk_ref='r.chunk_id')}
      WHERE {where}
      ORDER BY keyword_score DESC, c.id ASC
      LIMIT :limit
    """
    if not ident_keys and not p["qaux"] and not re.search(r"\w", query):
        return [], 0.0
    kinds = {i.key: i.kind for i in idents}
    rows = [_row(r) for r in session.execute(text(sql), p)]
    for i, r in enumerate(rows, start=1):
        r["keyword_rank"] = i
        r["keyword_score"] = float(r["keyword_score"])
        r["fts_rank"] = float(r["fts_rank"])
        r["matched_identifiers"] = [{"kind": kinds.get(v, "identifier"), "value": v} for v in sorted(r["matched_identifiers"] or [])]
    return rows, (time.perf_counter() - t0) * 1000


def hybrid_merge(vector_rows: list[dict[str, Any]], keyword_rows: list[dict[str, Any]], params: SearchParams) -> list[dict[str, Any]]:
    """Reciprocal Rank Fusion of the semantic (vector) and keyword lists, deduplicated by chunk ID.

    Each returned row keeps both individual ranks and scores (None when the chunk was not in
    that list) and `rrf_contributions` = {list: {"rank", "contribution"}} so the UI can show
    exactly how the final score was computed.
    """
    fused = fuse(
        {"semantic": [r["chunk_id"] for r in vector_rows], "keyword": [r["chunk_id"] for r in keyword_rows]},
        k=params.rrf_k,
        weights={"semantic": params.vector_weight, "keyword": params.keyword_weight},
    )
    by_id: dict[Any, dict[str, Any]] = {}
    for r in keyword_rows:
        by_id[r["chunk_id"]] = dict(r)
    for r in vector_rows:
        by_id.setdefault(r["chunk_id"], {}).update(r)
    out = []
    for rank, item in enumerate(fused[: params.top_k], start=1):
        row = by_id[item.item_id]
        row["hybrid_score"] = round(item.score, 6)
        row["hybrid_rank"] = rank
        row["rrf_contributions"] = {
            m: {"rank": item.ranks[m], "contribution": round(item.contributions[m], 6)} for m in item.ranks
        }
        out.append(row)
    return out


def fetch_parent_context(session: Session, parent_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, Any]]:
    if not parent_ids:
        return {}
    rows = session.execute(
        text("""SELECT c.id, c.heading, c.heading_path, COALESCE(c.reviewed_content, c.original_content) AS content,
                       c.source_page, c.token_count
                FROM document_chunks c WHERE c.id = ANY(:ids)"""),
        {"ids": parent_ids},
    )
    return {r.id: dict(r._mapping) for r in rows}
