"use client";

import { Files, Upload } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { DocumentsTable } from "@/components/documents-table";
import { Button, EmptyState, ErrorState, Input, LoadingBlock, PageHeader, Select } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useDocuments, useKnowledgeBases } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import { CLASSIFICATIONS } from "@/lib/types";

const STATUSES = ["uploaded", "scanning", "extracting", "extracted", "chunking", "review_required", "approved", "embedding", "indexed", "failed", "quarantined", "archived"];

export default function DocumentsPage() {
  const t = useT();
  const { can } = useAuth();
  const kbs = useKnowledgeBases();
  const [kb, setKb] = useState("");
  const [status, setStatus] = useState("");
  const [classification, setClassification] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 50;
  const docs = useDocuments({ kb_id: kb || undefined, status: status || undefined, classification: classification || undefined, q: q || undefined, limit, offset });
  const kbNames = useMemo(() => Object.fromEntries((kbs.data?.items ?? []).map((k) => [k.id, k.name])), [kbs.data]);
  return (
    <div>
      <PageHeader title={t("Documents")} description="Uploaded and connector-synchronized documents, with live processing status." actions={can("document.upload") && <Link href="/documents/upload"><Button variant="primary" icon={<Upload className="size-4" />}>{t("Upload document")}</Button></Link>} />
      <div className="mb-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        <div><label className="sr-only" htmlFor="f-q">{t("Search")}</label><Input id="f-q" placeholder={`${t("Search")}…`} value={q} onChange={(e) => { setQ(e.target.value); setOffset(0); }} /></div>
        <div><label className="sr-only" htmlFor="f-kb">{t("Knowledge base")}</label>
          <Select id="f-kb" value={kb} onChange={(e) => { setKb(e.target.value); setOffset(0); }}>
            <option value="">All knowledge bases</option>
            {kbs.data?.items.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
          </Select></div>
        <div><label className="sr-only" htmlFor="f-st">{t("Status")}</label>
          <Select id="f-st" value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }}>
            <option value="">All statuses</option>
            {STATUSES.map((s) => <option key={s} value={s}>{t(s)}</option>)}
          </Select></div>
        <div><label className="sr-only" htmlFor="f-cl">{t("Classification")}</label>
          <Select id="f-cl" value={classification} onChange={(e) => { setClassification(e.target.value); setOffset(0); }}>
            <option value="">All classifications</option>
            {CLASSIFICATIONS.map((c) => <option key={c} value={c}>{t(c)}</option>)}
          </Select></div>
      </div>
      {docs.isPending ? <LoadingBlock rows={6} /> : docs.error ? <ErrorState error={docs.error} onRetry={() => docs.refetch()} /> : docs.data.items.length === 0 ? (
        <EmptyState icon={<Files className="size-8" />} title={t("No data yet")} description="No documents match these filters." />
      ) : (
        <div className="rounded-xl border border-border bg-surface">
          <DocumentsTable items={docs.data.items} kbNames={kbNames} />
          <div className="flex items-center justify-between px-3 py-2 text-xs text-muted">
            <span>{offset + 1}–{offset + docs.data.items.length} / {docs.data.total}</span>
            <div className="flex gap-2">
              <Button size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))}>Previous</Button>
              <Button size="sm" disabled={offset + limit >= docs.data.total} onClick={() => setOffset(offset + limit)}>Next</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
