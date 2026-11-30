"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { DocumentsTable } from "@/components/documents-table";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, Checkbox, ConfirmDialog, EmptyState, ErrorState, Field, InlineError, Input, KV, LoadingBlock, PageHeader, Select, Textarea } from "@/components/ui";
import { apiDelete, apiGet, apiPatch, apiPut } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, fmtNumber } from "@/lib/format";
import { useDocuments } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import type { KbGrant, KnowledgeBase, MemberRow, RolesResponse } from "@/lib/types";

function GrantsEditor({ kb }: { kb: KnowledgeBase }) {
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [grants, setGrants] = useState<KbGrant[]>(kb.permissions ?? []);
  useEffect(() => setGrants(kb.permissions ?? []), [kb.permissions]);
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => apiGet<RolesResponse>("/admin/roles") });
  const users = useQuery({ queryKey: ["admin-users"], queryFn: () => apiGet<MemberRow[]>("/admin/users"), enabled: can("system.configure") || can("audit.read"), retry: false });
  const save = useMutation({
    mutationFn: () => apiPut<KnowledgeBase>(`/knowledge-bases/${kb.id}/permissions`, grants.map((g) => ({ principal_type: g.principal_type, user_id: g.user_id ?? null, role_key: g.role_key ?? null, access_level: g.access_level }))),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["kb", kb.id] });
      toast("success", "Access grants saved");
    },
  });
  const editable = (kb.access_level ?? 0) >= 3 && can("knowledge.update");
  const set = (i: number, patch: Partial<KbGrant>) => setGrants((g) => g.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  return (
    <Card title="Access grants" actions={editable && <Button size="sm" variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Save grants</Button>}>
      <p className="mb-3 text-xs text-muted">
        {kb.visibility === "organization" ? "Everyone in the organization can read this knowledge base. Grants add write or manage access." : "Only the principals below can access this knowledge base."} Document classification and ACLs still apply.
      </p>
      {grants.length === 0 && <p className="text-sm text-muted">No explicit grants.</p>}
      <ul className="space-y-2">
        {grants.map((g, i) => (
          <li key={i} className="flex flex-wrap items-center gap-2">
            <Badge>{g.principal_type}</Badge>
            {g.principal_type === "role" ? (
              <Select aria-label="Role" className="w-48" value={g.role_key ?? ""} disabled={!editable} onChange={(e) => set(i, { role_key: e.target.value })}>
                {(roles.data?.roles ?? []).map((r) => <option key={r.key} value={r.key}>{r.name}</option>)}
              </Select>
            ) : users.data ? (
              <Select aria-label="User" className="w-56" value={g.user_id ?? ""} disabled={!editable} onChange={(e) => set(i, { user_id: e.target.value })}>
                {users.data.map((u) => <option key={u.user_id} value={u.user_id}>{u.email ?? u.display_name}</option>)}
              </Select>
            ) : (
              <span className="text-sm">{g.user_email ?? g.user_name ?? g.user_id}</span>
            )}
            <Select aria-label="Access level" className="w-32" value={g.access_level} disabled={!editable} onChange={(e) => set(i, { access_level: e.target.value as KbGrant["access_level"] })}>
              <option value="read">read</option>
              <option value="write">write</option>
              <option value="manage">manage</option>
            </Select>
            {editable && <Button size="sm" variant="ghost" aria-label="Remove grant" onClick={() => setGrants((x) => x.filter((_, j) => j !== i))}><Trash2 className="size-4" /></Button>}
          </li>
        ))}
      </ul>
      {editable && (
        <div className="mt-3 flex gap-2">
          <Button size="sm" icon={<Plus className="size-4" />} onClick={() => setGrants((g) => [...g, { principal_type: "role", role_key: roles.data?.roles[0]?.key ?? "support_engineer", access_level: "read" }])}>Role grant</Button>
          {users.data && <Button size="sm" icon={<Plus className="size-4" />} onClick={() => setGrants((g) => [...g, { principal_type: "user", user_id: users.data?.[0]?.user_id, access_level: "read" }])}>User grant</Button>}
        </div>
      )}
      <div className="mt-2"><InlineError error={save.error} /></div>
    </Card>
  );
}

export default function KnowledgeBaseDetail() {
  const t = useT();
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const toast = useToast();
  const qc = useQueryClient();
  const { can, allowedClassifications } = useAuth();
  const kbq = useQuery({ queryKey: ["kb", id], queryFn: () => apiGet<KnowledgeBase>(`/knowledge-bases/${id}`) });
  const docs = useDocuments({ kb_id: id, limit: 200 });
  const [edit, setEdit] = useState<Partial<KnowledgeBase> | null>(null);
  const [confirm, setConfirm] = useState(false);
  const save = useMutation({
    mutationFn: (body: Partial<KnowledgeBase>) => apiPatch<KnowledgeBase>(`/knowledge-bases/${id}`, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["kb", id] });
      qc.invalidateQueries({ queryKey: ["kbs"] });
      setEdit(null);
      toast("success", t("Saved"));
    },
  });
  const del = useMutation({
    mutationFn: () => apiDelete(`/knowledge-bases/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["kbs"] });
      router.push("/knowledge-bases");
    },
  });
  if (kbq.isPending) return <LoadingBlock rows={5} />;
  if (kbq.error) return <ErrorState error={kbq.error} onRetry={() => kbq.refetch()} />;
  const kb = kbq.data;
  const canWrite = (kb.access_level ?? 0) >= 2 || kb.visibility === "organization";
  return (
    <div className="space-y-5">
      <PageHeader
        title={kb.name}
        description={kb.description}
        actions={
          <>
            {can("document.upload") && canWrite && <Link href={`/documents/upload?kb=${kb.id}`}><Button variant="primary" icon={<Upload className="size-4" />}>{t("Upload document")}</Button></Link>}
            {can("knowledge.update") && !edit && <Button onClick={() => setEdit({ name: kb.name, description: kb.description, default_classification: kb.default_classification, visibility: kb.visibility, auto_publish: kb.auto_publish })}>{t("Edit")}</Button>}
            {can("knowledge.delete") && (kb.access_level ?? 0) >= 3 && <Button variant="danger" icon={<Trash2 className="size-4" />} onClick={() => setConfirm(true)}>{t("Delete")}</Button>}
          </>
        }
      />
      <div className="grid gap-5 lg:grid-cols-3">
        <Card title={t("Overview")} className="lg:col-span-1">
          {edit ? (
            <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); save.mutate(edit); }}>
              <Field label={t("Name")} htmlFor="e-name"><Input id="e-name" value={edit.name ?? ""} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Field>
              <Field label={t("Description")} htmlFor="e-desc"><Textarea id="e-desc" rows={3} value={edit.description ?? ""} onChange={(e) => setEdit({ ...edit, description: e.target.value })} /></Field>
              <Field label="Default classification" htmlFor="e-class">
                <Select id="e-class" value={edit.default_classification} onChange={(e) => setEdit({ ...edit, default_classification: e.target.value as KnowledgeBase["default_classification"] })}>
                  {allowedClassifications.map((c) => <option key={c} value={c}>{t(c)}</option>)}
                </Select>
              </Field>
              <Field label="Visibility" htmlFor="e-vis">
                <Select id="e-vis" value={edit.visibility} onChange={(e) => setEdit({ ...edit, visibility: e.target.value as KnowledgeBase["visibility"] })}>
                  <option value="organization">Whole organization</option>
                  <option value="restricted">Restricted</option>
                </Select>
              </Field>
              <Checkbox label="Auto-publish" checked={!!edit.auto_publish} onChange={(v) => setEdit({ ...edit, auto_publish: v })} />
              <InlineError error={save.error} />
              <div className="flex gap-2"><Button type="submit" variant="primary" loading={save.isPending}>{t("Save")}</Button><Button onClick={() => setEdit(null)}>{t("Cancel")}</Button></div>
            </form>
          ) : (
            <KV items={[
              ["Slug", kb.slug],
              [t("Classification"), t(kb.default_classification)],
              ["Visibility", kb.visibility],
              ["Auto-publish", kb.auto_publish ? "yes" : "no (manual review)"],
              [t("Documents"), `${fmtNumber(kb.documents)} (${fmtNumber(kb.indexed_documents)} indexed)`],
              ["Searchable chunks", fmtNumber(kb.searchable_chunks)],
              ["Default chunking", kb.default_chunking_config ? `${kb.default_chunking_config.name}` : "Organization default"],
              ["Your access", ["none", "read", "write", "manage"][kb.access_level ?? 0]],
              [t("Created"), fmtDate(kb.created_at)],
            ]} />
          )}
        </Card>
        <div className="lg:col-span-2"><GrantsEditor kb={kb} /></div>
      </div>
      <Card title={t("Documents")}>
        {docs.isPending ? <LoadingBlock /> : docs.error ? <ErrorState error={docs.error} /> : docs.data.items.length === 0 ? (
          <EmptyState title={t("No data yet")} description="This knowledge base has no documents." />
        ) : (
          <DocumentsTable items={docs.data.items} />
        )}
      </Card>
      <ConfirmDialog
        open={confirm}
        danger
        title={`Delete ${kb.name}?`}
        message="All documents in this knowledge base are removed from search immediately and purged according to the retention policy."
        confirmLabel={t("Delete")}
        busy={del.isPending}
        error={del.error}
        onCancel={() => setConfirm(false)}
        onConfirm={() => del.mutate()}
      />
    </div>
  );
}
