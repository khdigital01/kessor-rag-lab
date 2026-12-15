"use client";

import { useQuery } from "@tanstack/react-query";
import { Badge, Card, ErrorState, KV, LoadingBlock, PageHeader, StatusPill, Table } from "@/components/ui";
import { apiGet } from "@/lib/api";
import { fmtDate, shortId } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { LlmSecuritySummary } from "@/lib/types";

interface SecurityPosture {
  row_level_security: { tables: { table: string; enabled: boolean }[]; tables_without_rls: string[] };
  database_roles: { role: string; bypass_rls: boolean; superuser: boolean }[];
  malware_scanning: { required: boolean; reachable: boolean; version?: string; error?: string };
  uploads: { max_mb: number; allowed_types: string[]; max_zip_uncompressed_mb: number; max_zip_ratio: number };
  parsing: { sandbox: string; memory_mb: number; timeout_s: number; ocr: boolean; ocr_languages: string };
  connectors: { allowed_hosts: string[]; allow_private_networks: boolean };
  sessions: { cookie_secure: boolean; ttl_s: number; idle_s: number };
  external_ai_apis: string;
  llm: string;
  retention: Record<string, number>;
}

export default function SecurityPage() {
  const t = useT();
  const q = useQuery({ queryKey: ["admin-security"], queryFn: () => apiGet<SecurityPosture>("/admin/security") });
  if (q.isPending) return <LoadingBlock rows={8} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const s = q.data;
  return (
    <div className="space-y-5">
      <PageHeader title={t("Security")} description="Live security posture of this deployment." />
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Database roles">
          <Table>
            <thead><tr><th>Role</th><th>Bypass RLS</th><th>Superuser</th></tr></thead>
            <tbody>{s.database_roles.map((r) => <tr key={r.role}><td><code>{r.role}</code></td><td><StatusPill status={r.bypass_rls ? "error" : "ok"} label={r.bypass_rls ? "yes" : "no"} /></td><td><StatusPill status={r.superuser ? "error" : "ok"} label={r.superuser ? "yes" : "no"} /></td></tr>)}</tbody>
          </Table>
        </Card>
        <Card title="Malware scanning and uploads">
          <KV items={[
            ["Scanning required", s.malware_scanning.required ? "yes" : "no"],
            ["ClamAV", s.malware_scanning.reachable ? <StatusPill key="c" status="ok" label={s.malware_scanning.version ?? "reachable"} /> : <StatusPill key="c" status="error" label={s.malware_scanning.error ?? "unreachable"} />],
            ["Max upload", `${s.uploads.max_mb} MB`],
            ["Allowed types", s.uploads.allowed_types.join(" ")],
            ["Archive limits", `${s.uploads.max_zip_uncompressed_mb} MB uncompressed, ratio ≤ ${s.uploads.max_zip_ratio}`],
            ["Parser sandbox", `${s.parsing.sandbox} · ${s.parsing.memory_mb} MB · ${s.parsing.timeout_s}s`],
            ["OCR", s.parsing.ocr ? `local Tesseract (${s.parsing.ocr_languages})` : "disabled"],
          ]} />
        </Card>
        <Card title="Row-level security">
          {s.row_level_security.tables_without_rls.length === 0 ? <p className="mb-2 text-sm text-success">All tenant tables enforce row-level security.</p> : <p className="mb-2 text-sm text-danger">Tables without RLS: {s.row_level_security.tables_without_rls.join(", ")}</p>}
          <div className="flex flex-wrap gap-1">{s.row_level_security.tables.map((x) => <Badge key={x.table} tone={x.enabled ? "success" : "neutral"}>{x.table}</Badge>)}</div>
        </Card>
        <Card title="Data sovereignty and sessions">
          <KV items={[
            ["External AI APIs", s.external_ai_apis],
            ["Generative LLM", s.llm],
            ["Connector allow-list", s.connectors.allowed_hosts.length ? s.connectors.allowed_hosts.join(", ") : "empty (no outbound fetches)"],
            ["Private networks for connectors", s.connectors.allow_private_networks ? "allowed" : "blocked"],
            ["Secure cookie", s.sessions.cookie_secure ? "yes (HTTPS)" : "no (development HTTP)"],
            ["Session lifetime", `${Math.round(s.sessions.ttl_s / 3600)} h, idle ${Math.round(s.sessions.idle_s / 60)} min`],
            ...Object.entries(s.retention).map(([k, v]) => [k.replaceAll("_", " "), String(v)] as [string, string]),
          ]} />
        </Card>
      </div>
      <LlmGateway />
    </div>
  );
}

function LlmGateway() {
  const q = useQuery({ queryKey: ["llm-security"], queryFn: () => apiGet<LlmSecuritySummary>("/llm/security-summary") });
  if (q.isPending) return <LoadingBlock rows={4} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data;
  const c = d.configuration;
  return (
    <section className="space-y-3" data-testid="llm-gateway">
      <h2 className="text-lg font-semibold">LLM security gateway</h2>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Configuration">
          <KV items={[
            ["Answer generation", c.llm_enabled ? <StatusPill key="e" status="pending" label="enabled" /> : <StatusPill key="e" status="ok" label="disabled (retrieval only)" />],
            ["Default mode", c.default_mode],
            ["External models", c.allow_external_llm ? <StatusPill key="x" status="error" label="allowed by configuration" /> : <StatusPill key="x" status="ok" label="blocked" />],
            ...c.modes.map((m) => [m.mode, m.mode === "retrieval_only" ? "always available" : m.available ? `${m.provider?.model} (${m.destination})` : m.reason ?? "unavailable"] as [string, string]),
            ["Fallback", c.fallback],
          ]} />
        </Card>
        <Card title="Classification policy">
          <Table>
            <thead><tr><th>Classification</th><th>Local model</th><th>External model</th></tr></thead>
            <tbody>{Object.entries(d.policy_matrix).map(([k, v]) => <tr key={k}><td>{k}</td><td>{v.local}</td><td>{v.external}</td></tr>)}</tbody>
          </Table>
        </Card>
        <Card title="Requests (last 30 days)">
          <KV items={[
            ["External transmissions", d.external_transmissions],
            ["Test mock provider requests", d.mock_provider_requests ?? 0],
            ["Blocked by policy", d.blocked_requests],
            ["Redactions", Object.keys(d.redaction_events).length ? Object.entries(d.redaction_events).map(([k, v]) => `${k} ×${v}`).join(", ") : "none"],
            ["Prompt-injection flags", d.injection_flags],
          ]} />
          {d.requests.length > 0 && (
            <Table className="mt-2">
              <thead><tr><th>Kind</th><th>Mode</th><th>Status</th><th>Decision</th><th>Count</th></tr></thead>
              <tbody>{d.requests.map((r, i) => <tr key={i}><td>{r.kind}</td><td>{r.mode}</td><td>{r.status}</td><td>{r.decision}</td><td className="tabular-nums">{r.count}</td></tr>)}</tbody>
            </Table>
          )}
          <p className="mt-2 text-xs text-muted">{d.note}</p>
        </Card>
        <Card title="Model inventory">
          <Table>
            <thead><tr><th>Model</th><th>Type</th><th>Revision / endpoint</th><th>Status</th></tr></thead>
            <tbody>{d.model_inventory.map((m) => <tr key={`${m.role}-${m.name}`}><td>{m.name}</td><td>{m.type}{m.license ? ` · ${m.license}` : ""}</td><td><code className="text-xs">{m.revision ? m.revision.slice(0, 12) : m.endpoint ?? "—"}</code></td><td>{m.status}</td></tr>)}</tbody>
          </Table>
        </Card>
      </div>
      {d.recent_denied.length > 0 && (
        <Card title="Recently blocked requests">
          <Table>
            <thead><tr><th>When</th><th>Request</th><th>Mode</th><th>Classification</th><th>Reasons</th></tr></thead>
            <tbody>{d.recent_denied.map((r) => <tr key={r.request_id}><td>{fmtDate(r.created_at)}</td><td><code>{shortId(r.request_id)}</code></td><td>{r.mode}</td><td>{r.classification}</td><td className="text-xs">{r.reasons.join("; ")}</td></tr>)}</tbody>
          </Table>
        </Card>
      )}
    </section>
  );
}
