"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plug, Plus, RefreshCw } from "lucide-react";
import { useState } from "react";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, EmptyState, ErrorState, Field, InlineError, Input, LoadingBlock, Modal, PageHeader, Select, StatusPill, Table, Textarea } from "@/components/ui";
import { apiGet, apiPost } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";
import { useKnowledgeBases } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import type { Classification, Connector, Job, SyncRun } from "@/lib/types";

const TYPES: Record<string, string> = {
  fixture: "Synthetic fixture directory (development)",
  website: "Approved websites",
  rest_api: "REST API source (read-only)",
  s3: "S3-compatible bucket (e.g. external S3)",
  external_kb: "Existing AskBase knowledge base",
  ticket_system: "Existing AskBase ticket system",
  database: "Read-only database source",
};
const PENDING = new Set(["external_kb", "ticket_system", "database"]);

function lines(s: string) {
  return s.split(/[\n,]/).map((x) => x.trim()).filter(Boolean);
}

function CreateConnector({ onClose }: { onClose: () => void }) {
  const t = useT();
  const toast = useToast();
  const qc = useQueryClient();
  const kbs = useKnowledgeBases();
  const { allowedClassifications } = useAuth();
  const [type, setType] = useState("fixture");
  const [name, setName] = useState("");
  const [kbId, setKbId] = useState("");
  const [cls, setCls] = useState<Classification>("internal");
  const [syncInterval, setSyncInterval] = useState("");
  const [secretRef, setSecretRef] = useState("");
  const [f, setF] = useState<Record<string, string>>({ path: "kb-articles" });
  const [mapping, setMapping] = useState('{\n  "classification_field": "visibility",\n  "classification_map": {"public": "public", "staff": "internal"}\n}');
  const set = (k: string) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  const config = (): Record<string, unknown> => {
    switch (type) {
      case "fixture": return { path: f.path };
      case "website": return { urls: lines(f.urls ?? ""), allowed_hosts: lines(f.hosts ?? "") };
      case "rest_api": return { url: f.url, items_path: f.items_path, id_field: f.id_field || "id", title_field: f.title_field || "title", updated_field: f.updated_field || undefined, allowed_hosts: lines(f.hosts ?? "") };
      case "s3": return { endpoint_url: f.endpoint_url, bucket: f.bucket, prefix: f.prefix ?? "", allowed_hosts: lines(f.hosts ?? "") };
      default: return {};
    }
  };
  const m = useMutation({
    mutationFn: () => {
      let pm: unknown = {};
      try { pm = mapping.trim() ? JSON.parse(mapping) : {}; } catch { throw new Error("Permission mapping must be valid JSON"); }
      return apiPost<Connector>("/connectors", { kb_id: kbId || kbs.data?.items[0]?.id, name, connector_type: type, config: config(), secret_ref: secretRef || null, permission_mapping: pm, default_classification: cls, sync_interval_minutes: syncInterval ? Number(syncInterval) : null, enabled: true });
    },
    onSuccess: (c) => { qc.invalidateQueries({ queryKey: ["connectors"] }); toast(c.warning ? "info" : "success", c.warning ?? `Connector ${c.name} created`); onClose(); },
  });
  return (
    <Modal open wide title="Create connector" onClose={onClose} footer={<><Button onClick={onClose}>{t("Cancel")}</Button><Button variant="primary" loading={m.isPending} disabled={name.length < 2} onClick={() => m.mutate()}>{t("Create")}</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("Name")} htmlFor="c-name"><Input id="c-name" value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Type" htmlFor="c-type"><Select id="c-type" value={type} onChange={(e) => setType(e.target.value)}>{Object.entries(TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></Field>
        <Field label={t("Knowledge base")} htmlFor="c-kb"><Select id="c-kb" value={kbId} onChange={(e) => setKbId(e.target.value)}>{kbs.data?.items.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}</Select></Field>
        <Field label="Default classification" htmlFor="c-cls"><Select id="c-cls" value={cls} onChange={(e) => setCls(e.target.value as Classification)}>{allowedClassifications.map((c) => <option key={c} value={c}>{t(c)}</option>)}</Select></Field>
        {PENDING.has(type) && <p className="rounded-md bg-warning/10 p-2 text-xs text-warning sm:col-span-2">The integration contract (endpoint, schema, credentials) for this source has not been provided yet. The connector can be registered, but syncing reports “not configured” until the contract is implemented.</p>}
        {type === "fixture" && <Field label="Fixture subdirectory" htmlFor="c-path"><Input id="c-path" value={f.path ?? ""} onChange={set("path")} /></Field>}
        {type === "website" && <>
          <Field label="URLs (one per line)" htmlFor="c-urls"><Textarea id="c-urls" rows={4} value={f.urls ?? ""} onChange={set("urls")} /></Field>
          <Field label="Allowed hosts" htmlFor="c-hosts" hint="Must also be on the server allow-list"><Textarea id="c-hosts" rows={4} value={f.hosts ?? ""} onChange={set("hosts")} /></Field>
        </>}
        {type === "rest_api" && <>
          <Field label="URL" htmlFor="c-url"><Input id="c-url" value={f.url ?? ""} onChange={set("url")} /></Field>
          <Field label="Items path" htmlFor="c-ip" hint="Dot path to the record list, e.g. data.items"><Input id="c-ip" value={f.items_path ?? ""} onChange={set("items_path")} /></Field>
          <Field label="ID field" htmlFor="c-id"><Input id="c-id" value={f.id_field ?? ""} onChange={set("id_field")} placeholder="id" /></Field>
          <Field label="Title field" htmlFor="c-tf"><Input id="c-tf" value={f.title_field ?? ""} onChange={set("title_field")} placeholder="title" /></Field>
          <Field label="Updated field (incremental)" htmlFor="c-uf"><Input id="c-uf" value={f.updated_field ?? ""} onChange={set("updated_field")} /></Field>
          <Field label="Allowed hosts" htmlFor="c-h2"><Input id="c-h2" value={f.hosts ?? ""} onChange={set("hosts")} /></Field>
        </>}
        {type === "s3" && <>
          <Field label="Endpoint URL" htmlFor="c-ep"><Input id="c-ep" value={f.endpoint_url ?? ""} onChange={set("endpoint_url")} /></Field>
          <Field label="Bucket" htmlFor="c-b"><Input id="c-b" value={f.bucket ?? ""} onChange={set("bucket")} /></Field>
          <Field label="Prefix" htmlFor="c-p"><Input id="c-p" value={f.prefix ?? ""} onChange={set("prefix")} /></Field>
          <Field label="Allowed hosts" htmlFor="c-h3"><Input id="c-h3" value={f.hosts ?? ""} onChange={set("hosts")} /></Field>
        </>}
        <Field label="Secret reference" htmlFor="c-sec" hint="Name of a mounted secret file (/run/secrets/<name>). Never paste the secret itself."><Input id="c-sec" value={secretRef} onChange={(e) => setSecretRef(e.target.value)} pattern="[A-Za-z0-9_.-]*" /></Field>
        <Field label="Sync interval (minutes)" htmlFor="c-int" hint="Empty = manual only; minimum 5"><Input id="c-int" type="number" min={5} value={syncInterval} onChange={(e) => setSyncInterval(e.target.value)} /></Field>
        <div className="sm:col-span-2"><Field label="Permission mapping (JSON)" htmlFor="c-map" hint="Maps source permissions to AskBase classification and role ACLs."><Textarea id="c-map" rows={5} value={mapping} onChange={(e) => setMapping(e.target.value)} /></Field></div>
      </div>
      <div className="mt-3"><InlineError error={m.error} /></div>
    </Modal>
  );
}

function Runs({ id }: { id: string }) {
  const runs = useQuery({ queryKey: ["connector-runs", id], queryFn: () => apiGet<SyncRun[]>(`/connectors/${id}/runs`), refetchInterval: (q) => (q.state.data?.some((r) => r.status === "running") ? 2000 : false) });
  if (runs.isPending) return <LoadingBlock rows={2} />;
  if (runs.error) return <ErrorState error={runs.error} />;
  if (!runs.data.length) return <p className="text-sm text-muted">No sync runs yet.</p>;
  return (
    <Table>
      <thead><tr><th>Mode</th><th>Status</th><th>Seen</th><th>Created</th><th>Updated</th><th>Unchanged</th><th>Deleted</th><th>Failed</th><th>Started</th></tr></thead>
      <tbody>{runs.data.map((r) => (
        <tr key={r.id}><td>{r.mode}</td><td><StatusPill status={r.status} />{r.error_message && <div className="max-w-60 truncate text-xs text-danger" title={r.error_message}>{r.error_message}</div>}</td>
          <td>{r.items_seen}</td><td>{r.items_created}</td><td>{r.items_updated}</td><td>{r.items_unchanged}</td><td>{r.items_deleted}</td><td>{r.items_failed}</td><td className="whitespace-nowrap text-xs text-muted">{fmtDate(r.started_at)}</td></tr>
      ))}</tbody>
    </Table>
  );
}

export default function ConnectorsPage() {
  const t = useT();
  const toast = useToast();
  const qc = useQueryClient();
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);
  const list = useQuery({ queryKey: ["connectors"], queryFn: () => apiGet<{ items: Connector[]; types: string[] }>("/connectors") });
  const sync = useMutation({
    mutationFn: ({ id, mode }: { id: string; mode: "full" | "incremental" }) => apiPost<Job>(`/connectors/${id}/sync`, { mode }),
    onSuccess: (_, v) => { toast("success", "Sync started"); setExpanded(v.id); qc.invalidateQueries({ queryKey: ["connector-runs", v.id] }); setTimeout(() => qc.invalidateQueries({ queryKey: ["connectors"] }), 3000); },
  });
  return (
    <div className="space-y-4">
      <PageHeader title={t("Connectors")} description="Knowledge sources synchronized into a knowledge base with checksums, version tracking, permission mapping and deletion handling."
        actions={can("connector.manage") && <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setOpen(true)}>Create connector</Button>} />
      <InlineError error={sync.error} />
      {list.isPending ? <LoadingBlock /> : list.error ? <ErrorState error={list.error} onRetry={() => list.refetch()} /> : list.data.items.length === 0 ? <EmptyState icon={<Plug className="size-8" />} title={t("No data yet")} description="No connectors configured." /> : (
        <div className="space-y-3">
          {list.data.items.map((c) => (
            <Card key={c.id} title={<span className="flex items-center gap-2">{c.name}<Badge>{c.connector_type}</Badge>{!c.enabled && <Badge tone="danger">disabled</Badge>}</span>}
              actions={can("connector.manage") && <>
                <Button size="sm" icon={<RefreshCw className="size-3.5" />} loading={sync.isPending && sync.variables?.id === c.id && sync.variables.mode === "incremental"} onClick={() => sync.mutate({ id: c.id, mode: "incremental" })}>{t("Incremental sync")}</Button>
                <Button size="sm" loading={sync.isPending && sync.variables?.id === c.id && sync.variables.mode === "full"} onClick={() => sync.mutate({ id: c.id, mode: "full" })}>{t("Full sync")}</Button>
              </>}>
              <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
                <span>{TYPES[c.connector_type] ?? c.connector_type}</span>
                <span className="text-muted">classification {t(c.default_classification)}</span>
                <span className="text-muted">interval {c.sync_interval_minutes ? `${c.sync_interval_minutes} min` : "manual"}</span>
                <span className="text-muted">last sync {fmtDate(c.last_sync_at)} {c.last_sync_status && <StatusPill status={c.last_sync_status} />}</span>
              </div>
              <code className="mt-2 block truncate text-xs text-muted">{JSON.stringify(c.config)}</code>
              <button type="button" className="mt-2 text-sm text-primary hover:underline" onClick={() => setExpanded(expanded === c.id ? null : c.id)} aria-expanded={expanded === c.id}>Sync history</button>
              {expanded === c.id && <div className="mt-2"><Runs id={c.id} /></div>}
            </Card>
          ))}
        </div>
      )}
      {open && <CreateConnector onClose={() => setOpen(false)} />}
    </div>
  );
}
