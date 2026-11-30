"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Plus, RefreshCw, Scissors, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { DocumentText } from "@/components/studio/document-text";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, ConfirmDialog, EmptyState, ErrorState, InlineError, KV, LoadingBlock, PageHeader, ProgressBar, Select, StatusPill, Table, Tabs } from "@/components/ui";
import { ApiError, apiDelete, apiGet, apiPost, apiPut, apiUpload } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtBytes, fmtDate, fmtNumber, shortId } from "@/lib/format";
import { PROCESSING } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import type { DocumentDetail, ExtractedText, Job, MemberRow, RolesResponse } from "@/lib/types";

type Tab = "overview" | "text" | "original" | "processing" | "access";
type AclRow = { principal_type: "user" | "role"; user_id?: string | null; role_key?: string | null; access: "read" | "write" };

function AclEditor({ doc }: { doc: DocumentDetail }) {
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [rows, setRows] = useState<AclRow[]>(doc.acl.map((a) => ({ principal_type: a.principal_type, user_id: a.user_id, role_key: a.role_key, access: a.access })));
  useEffect(() => setRows(doc.acl.map((a) => ({ principal_type: a.principal_type, user_id: a.user_id, role_key: a.role_key, access: a.access }))), [doc.acl]);
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => apiGet<RolesResponse>("/admin/roles") });
  const users = useQuery({ queryKey: ["admin-users"], queryFn: () => apiGet<MemberRow[]>("/admin/users"), enabled: can("system.configure") || can("audit.read"), retry: false });
  const save = useMutation({
    mutationFn: () => apiPut<DocumentDetail>(`/documents/${doc.id}/acl`, rows),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["document", doc.id] }); toast("success", "Access list saved"); },
  });
  const editable = can("knowledge.update");
  const set = (i: number, p: Partial<AclRow>) => setRows((r) => r.map((x, j) => (j === i ? { ...x, ...p } : x)));
  return (
    <Card title="Document access list" actions={editable && <Button size="sm" variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Save access list</Button>}>
      <p className="mb-3 text-xs text-muted">
        Without entries, anyone with knowledge base access and sufficient clearance can read the document. With entries, only listed users and roles can.
        Restricted documents always need at least one entry. Clearance still applies.
      </p>
      {rows.length === 0 && <p className="text-sm text-muted">No entries (knowledge base access applies).</p>}
      <ul className="space-y-2">
        {rows.map((r, i) => (
          <li key={i} className="flex flex-wrap items-center gap-2">
            <Badge>{r.principal_type}</Badge>
            {r.principal_type === "role" ? (
              <Select aria-label="Role" className="w-48" value={r.role_key ?? ""} disabled={!editable} onChange={(e) => set(i, { role_key: e.target.value })}>
                {(roles.data?.roles ?? []).map((x) => <option key={x.key} value={x.key}>{x.name}</option>)}
              </Select>
            ) : users.data ? (
              <Select aria-label="User" className="w-56" value={r.user_id ?? ""} disabled={!editable} onChange={(e) => set(i, { user_id: e.target.value })}>
                {users.data.map((u) => <option key={u.user_id} value={u.user_id}>{u.email ?? u.display_name}</option>)}
              </Select>
            ) : (
              <span className="text-sm">{doc.acl.find((a) => a.user_id === r.user_id)?.user_email ?? r.user_id}</span>
            )}
            <Select aria-label="Access" className="w-28" value={r.access} disabled={!editable} onChange={(e) => set(i, { access: e.target.value as AclRow["access"] })}>
              <option value="read">read</option>
              <option value="write">write</option>
            </Select>
            {editable && <Button size="sm" variant="ghost" aria-label="Remove entry" onClick={() => setRows((x) => x.filter((_, j) => j !== i))}><Trash2 className="size-4" /></Button>}
          </li>
        ))}
      </ul>
      {editable && (
        <div className="mt-3 flex gap-2">
          <Button size="sm" icon={<Plus className="size-4" />} onClick={() => setRows((r) => [...r, { principal_type: "role", role_key: roles.data?.roles[0]?.key ?? "support_engineer", access: "read" }])}>Role entry</Button>
          {users.data && <Button size="sm" icon={<Plus className="size-4" />} onClick={() => setRows((r) => [...r, { principal_type: "user", user_id: users.data?.[0]?.user_id, access: "read" }])}>User entry</Button>}
        </div>
      )}
      <div className="mt-2"><InlineError error={save.error} /></div>
    </Card>
  );
}

function JobsPanel({ doc }: { doc: DocumentDetail }) {
  const t = useT();
  const { can } = useAuth();
  const qc = useQueryClient();
  const [open, setOpen] = useState<string | null>(doc.jobs[0]?.id ?? null);
  const job = useQuery({ queryKey: ["job", open], queryFn: () => apiGet<Job>(`/jobs/${open}`), enabled: !!open, refetchInterval: (q) => (q.state.data && ["queued", "running"].includes(q.state.data.status) ? 2000 : false) });
  const action = useMutation({
    mutationFn: ({ id, kind }: { id: string; kind: "retry" | "cancel" }) => apiPost<Job>(`/jobs/${id}/${kind}`),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["document", doc.id] }); qc.invalidateQueries({ queryKey: ["job", open] }); },
  });
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title={t("Jobs")}>
        {doc.jobs.length === 0 ? <EmptyState title={t("No data yet")} /> : (
          <ul className="divide-y divide-border">
            {doc.jobs.map((j) => (
              <li key={j.id} className="flex items-center gap-2 py-2 text-sm">
                <button type="button" className={`min-w-0 flex-1 text-left hover:underline ${open === j.id ? "font-medium text-primary" : ""}`} onClick={() => setOpen(j.id)}>
                  {j.job_type} · {shortId(j.id)} · {fmtDate(j.created_at)}
                </button>
                <StatusPill status={j.status} />
                {can("document.upload") && ["failed", "cancelled"].includes(j.status) && <Button size="sm" onClick={() => action.mutate({ id: j.id, kind: "retry" })}>{t("Retry")}</Button>}
                {can("document.upload") && ["queued", "running"].includes(j.status) && <Button size="sm" variant="ghost" onClick={() => action.mutate({ id: j.id, kind: "cancel" })}>{t("Cancel")}</Button>}
              </li>
            ))}
          </ul>
        )}
        <InlineError error={action.error} />
      </Card>
      <Card title="Job log (no document content is logged)">
        {!open ? <p className="text-sm text-muted">Select a job.</p> : job.isPending ? <LoadingBlock /> : job.error ? <ErrorState error={job.error} /> : (
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-sm"><StatusPill status={job.data.status} /><span>{job.data.stage}</span><span className="ml-auto tabular-nums">{job.data.progress}%</span></div>
            <ProgressBar value={job.data.progress} label="job progress" />
            {job.data.error_message && <p className="text-sm text-danger">{job.data.error_code}: {job.data.error_message}</p>}
            <ol className="max-h-80 space-y-1 overflow-auto font-mono text-xs" aria-live="polite">
              {(job.data.events ?? []).map((e, i) => (
                <li key={i} className={e.level === "error" ? "text-danger" : e.level === "warning" ? "text-warning" : ""}>
                  <span className="text-muted">{new Date(e.created_at).toLocaleTimeString()}</span> [{e.stage}] {e.message}
                </li>
              ))}
            </ol>
          </div>
        )}
      </Card>
    </div>
  );
}

export default function DocumentDetailPage() {
  const t = useT();
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const toast = useToast();
  const qc = useQueryClient();
  const { can } = useAuth();
  const [tab, setTab] = useState<Tab>("overview");
  const [confirm, setConfirm] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const q = useQuery({
    queryKey: ["document", id],
    queryFn: () => apiGet<DocumentDetail>(`/documents/${id}`),
    refetchInterval: (s) => (s.state.data && PROCESSING.has(s.state.data.status) ? 2500 : false),
  });
  const extracted = useQuery({
    queryKey: ["extracted", id, q.data?.latest_version_id],
    queryFn: () => apiGet<ExtractedText>(`/documents/${id}/extracted-text`),
    enabled: tab === "text" && !!q.data,
    retry: false,
  });
  const del = useMutation({
    mutationFn: () => apiDelete<{ vectors_removed: number; purge: string }>(`/documents/${id}`),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["documents"] });
      toast("success", `Document deleted; ${r.vectors_removed} vectors removed from search (purge ${r.purge}).`);
      router.push("/documents");
    },
  });
  const reextract = useMutation({ mutationFn: () => apiPost<Job>(`/documents/${id}/extract`), onSuccess: () => qc.invalidateQueries({ queryKey: ["document", id] }) });
  const newVersion = useMutation({
    mutationFn: (f: File) => { const form = new FormData(); form.append("file", f); return apiUpload(`/documents/${id}/versions`, form); },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["document", id] }); toast("success", "New version uploaded"); },
  });

  if (q.isPending) return <LoadingBlock rows={6} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data;
  const latest = d.versions[0];
  const isPdf = d.mime_type === "application/pdf";
  const deleted = !!d.deleted_at;
  return (
    <div className="space-y-4" data-testid="document-detail" data-document-id={d.id}>
      <PageHeader
        title={d.title}
        description={<span className="flex flex-wrap items-center gap-2"><StatusPill status={d.status} testId="document-status" />{d.status_detail && <span>{d.status_detail}</span>}<span>· {d.kb_name}</span></span>}
        actions={!deleted && (
          <>
            {can("chunk.preview") && <Link href={`/chunking-studio?document=${d.id}`}><Button variant="primary" icon={<Scissors className="size-4" />} data-testid="open-studio">{t("Open in Chunking Studio")}</Button></Link>}
            {can("document.upload") && <Button icon={<RefreshCw className="size-4" />} loading={reextract.isPending} onClick={() => reextract.mutate()}>{t("Re-extract")}</Button>}
            {can("document.upload") && (
              <>
                <input ref={fileRef} type="file" className="sr-only" aria-label={t("Upload new version")} onChange={(e) => e.target.files?.[0] && newVersion.mutate(e.target.files[0])} />
                <Button icon={<Upload className="size-4" />} loading={newVersion.isPending} onClick={() => fileRef.current?.click()}>{t("Upload new version")}</Button>
              </>
            )}
            {(can("knowledge.delete") || can("document.upload")) && <Button variant="danger" icon={<Trash2 className="size-4" />} onClick={() => setConfirm(true)} data-testid="delete-document">{t("Delete")}</Button>}
          </>
        )}
      />
      {PROCESSING.has(d.status) && <div className="max-w-md"><ProgressBar value={d.progress} label="processing progress" /></div>}
      <InlineError error={reextract.error || newVersion.error} />
      <Tabs label="Document sections" value={tab} onChange={setTab} tabs={[
        { value: "overview", label: t("Overview") },
        { value: "text", label: t("Extracted text"), testId: "tab-text" },
        ...(isPdf ? [{ value: "original" as Tab, label: t("Original document"), testId: "tab-original" }] : []),
        { value: "processing", label: t("Processing") },
        { value: "access", label: t("Access control") },
      ]} />
      {tab === "overview" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title={t("Metadata")}>
            <KV items={[
              ["ID", <code key="id" className="text-xs">{d.id}</code>],
              [t("Classification"), <StatusPill key="c" status={d.classification} />],
              ["Source", `${d.source_type}${d.source_uri ? ` · ${d.source_uri}` : ""}`],
              ["File", `${d.original_filename ?? "—"} · ${d.mime_type ?? ""} · ${fmtBytes(d.file_size)}`],
              ["SHA-256", <code key="s" className="break-all text-xs">{d.sha256}</code>],
              [t("Language"), d.language ?? "—"],
              ["Searchable version", d.active_version_id ? `v${d.versions.find((v) => v.id === d.active_version_id)?.version_number ?? "?"}` : "none"],
              ["Sensitive content", d.sensitive_flags?.total ? Object.entries(d.sensitive_flags.counts ?? {}).map(([k, v]) => `${k}: ${v}`).join(", ") : "none detected"],
              [t("Created"), fmtDate(d.created_at)],
              [t("Updated"), fmtDate(d.updated_at)],
            ]} />
            {(d.sensitive_flags?.high_risk?.length ?? 0) > 0 && <p className="mt-3 rounded-md bg-warning/10 p-2 text-xs text-warning">High-risk findings ({d.sensitive_flags.high_risk?.join(", ")}). Review the chunks before approval.</p>}
          </Card>
          <Card title={t("Versions")}>
            <Table>
              <thead><tr><th>v</th><th>{t("Status")}</th><th>Pages</th><th>{t("Tokens")}</th><th>Scan</th><th>{t("Created")}</th></tr></thead>
              <tbody>
                {d.versions.map((v) => (
                  <tr key={v.id}>
                    <td>{v.version_number}{v.id === d.active_version_id && <Badge tone="success">active</Badge>}</td>
                    <td><StatusPill status={v.status === "stored" ? "uploaded" : v.status} label={v.status} /></td>
                    <td className="tabular-nums">{v.page_count ?? "—"}</td>
                    <td className="tabular-nums">{fmtNumber(v.token_count)}</td>
                    <td className="text-xs">{(v.scan_result as { clean?: boolean }).clean === true ? "clean" : (v.scan_result as { signature?: string }).signature ?? "—"}</td>
                    <td className="text-xs text-muted">{fmtDate(v.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
            {latest && Array.isArray((latest.extraction_metadata as { warnings?: string[] }).warnings) && ((latest.extraction_metadata as { warnings: string[] }).warnings.length > 0) && (
              <ul className="mt-3 list-disc pl-5 text-xs text-warning">{(latest.extraction_metadata as { warnings: string[] }).warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
            )}
          </Card>
          <Card title={`${t("Chunk set")}s`} className="lg:col-span-2">
            {d.chunk_sets.length === 0 ? <p className="text-sm text-muted">No chunks yet.</p> : (
              <ul className="divide-y divide-border">
                {d.chunk_sets.map((s) => (
                  <li key={s.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                    <StatusPill status={s.status} />
                    <span>{s.strategy}</span>
                    <span className="text-xs text-muted">{String((s.stats as { total_chunks?: number }).total_chunks ?? "?")} chunks · {fmtDate(s.created_at)}</span>
                    {can("chunk.preview") && <Link className="ml-auto text-primary hover:underline" href={`/chunking-studio?document=${d.id}&set=${s.id}`}>{t("Open in Chunking Studio")}</Link>}
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}
      {tab === "text" && (
        extracted.isPending ? <LoadingBlock rows={8} /> : extracted.error ? (
          extracted.error instanceof ApiError && extracted.error.code === "not_extracted" ? <EmptyState title="Not extracted yet" description={extracted.error.message} /> : <ErrorState error={extracted.error} onRetry={() => extracted.refetch()} />
        ) : <Card><DocumentText data={extracted.data} highlight={null} /></Card>
      )}
      {tab === "original" && isPdf && (
        <Card title={t("Original document")} actions={<a className="flex items-center gap-1 text-sm text-primary hover:underline" href={`/api/v1/documents/${d.id}/original`} target="_blank" rel="noreferrer">Open in new tab <ExternalLink className="size-3.5" /></a>}>
          <iframe title="Original PDF" src={`/api/v1/documents/${d.id}/original`} className="h-[75vh] w-full rounded-md border border-border bg-white" data-testid="pdf-viewer" />
        </Card>
      )}
      {tab === "processing" && <JobsPanel doc={d} />}
      {tab === "access" && <AclEditor doc={d} />}
      <ConfirmDialog
        open={confirm}
        danger
        title={`${t("Delete")}: ${d.title}`}
        message="The document is removed from search immediately (all vectors are deleted). Stored files and extracted text are purged according to the retention policy. This cannot be undone."
        confirmLabel={t("Delete")}
        busy={del.isPending}
        error={del.error}
        onCancel={() => setConfirm(false)}
        onConfirm={() => del.mutate()}
      />
    </div>
  );
}
