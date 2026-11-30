"use client";

import { useQuery } from "@tanstack/react-query";
import { Badge, Card, ErrorState, KV, LoadingBlock, PageHeader, StatusPill, Table } from "@/components/ui";
import { apiGet } from "@/lib/api";
import { useT } from "@/lib/i18n";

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
    </div>
  );
}
