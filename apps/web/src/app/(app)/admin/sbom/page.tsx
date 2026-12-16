"use client";

import { useQuery } from "@tanstack/react-query";
import { Download, PackageCheck } from "lucide-react";
import { Badge, Card, EmptyState, ErrorState, KV, LoadingBlock, PageHeader, StatusPill, Table } from "@/components/ui";
import { apiGet, buildUrl } from "@/lib/api";
import { useT } from "@/lib/i18n";

const SEVERITIES = ["Critical", "High", "Medium", "Low", "Negligible", "Unknown"] as const;
const FORMATS: { key: string; file: string; label: string }[] = [
  { key: "cyclonedx", file: "cdx.json", label: "CycloneDX" },
  { key: "spdx", file: "spdx.json", label: "SPDX" },
  { key: "syft", file: "syft.json", label: "Syft" },
];

interface ScanSummary {
  generated_on: string;
  sboms: { name: string; components: number; formats: string[] }[];
  vulnerabilities: { target: string; counts: Record<string, number>; critical_with_fix: number }[];
  fixable: { target: string; id: string; severity: string; package: string; installed: string; fixed_in: string[]; excepted_until: string | null }[];
  secrets: { report: string; findings: number | null }[];
  sast: { by_severity: Record<string, number>; scan_errors: number } | null;
  exceptions: { id: string; scope?: string; justification: string; owner: string; expires: string; kind?: string }[];
  gate: { passed: boolean; blocking: number; failures: string[] };
}

interface SupplyChain {
  available: boolean;
  refresh_command: string;
  summary: ScanSummary | null;
  model_inventory: { name: string; type?: string; revision?: string; license?: string; source?: string; weights?: { format?: string; sha256?: string } }[];
  generative_models_note: string | null;
}

/** What each SBOM describes, in plain words. */
function describe(name: string): string {
  if (name === "source") return "Source code dependencies (Python and Node.js lock files)";
  const m = name.match(/^image-(.+?)-(dev|release|[\w.]+)$/);
  return m ? `Container image: ${m[1]} (${m[2]})` : name;
}

export default function SbomPage() {
  const t = useT();
  const q = useQuery({ queryKey: ["supply-chain"], queryFn: () => apiGet<SupplyChain>("/admin/supply-chain") });
  if (q.isPending) return <LoadingBlock rows={8} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data;
  const s = d.summary;
  return (
    <div className="space-y-5" data-testid="sbom-page">
      <PageHeader
        title={t("SBOM and supply chain")}
        description="A Software Bill of Materials (SBOM) lists every component inside the lab's code and container images. It is scanned for known vulnerabilities and leaked secrets before each release. Lab 13 explains how."
      />
      {!d.available || !s ? (
        <EmptyState
          icon={<PackageCheck className="size-8" />}
          title="No SBOM has been generated on this server yet"
          description={<>Run <code>{d.refresh_command}</code> in the project folder, then reload this page.</>}
        />
      ) : (
        <>
          <div className="grid gap-5 lg:grid-cols-3">
            <Card title="Release gate" testId="sbom-gate">
              <div className="flex items-center gap-2">
                <StatusPill status={s.gate.passed ? "ok" : "error"} label={s.gate.passed ? "PASS" : `FAIL · ${s.gate.blocking} blocking`} />
                <span className="text-sm text-muted">scanned {s.generated_on}</span>
              </div>
              <p className="mt-2 text-xs text-muted">Fails on any leaked secret, an unexcepted Semgrep ERROR, or an unexcepted Critical vulnerability that has a fix.</p>
              {!s.gate.passed && <ul className="mt-2 list-disc pl-5 text-xs">{s.gate.failures.slice(0, 10).map((f) => <li key={f}>{f}</li>)}</ul>}
            </Card>
            <Card title="Secret scan (Gitleaks)">
              <KV items={s.secrets.map((x) => [x.report.replace("gitleaks-", "").replace(".json", "") === "git" ? "Git history" : "Working folder",
                x.findings === null ? <StatusPill key={x.report} status="pending" label="not run" /> : <StatusPill key={x.report} status={x.findings ? "error" : "ok"} label={`${x.findings} finding(s)`} />])} />
              <p className="mt-2 text-xs text-muted">Values are redacted in the reports.</p>
            </Card>
            <Card title="Static analysis (Semgrep)">
              {s.sast ? (
                <KV items={[
                  ...Object.entries(s.sast.by_severity).sort().map(([k, v]) => [k, String(v)] as [string, string]),
                  ["Scan errors", String(s.sast.scan_errors)],
                ]} />
              ) : <StatusPill status="pending" label="not run" />}
              <p className="mt-2 text-xs text-muted">ERROR findings block a release unless an exception with an owner and expiry date is recorded.</p>
            </Card>
          </div>

          <Card title="SBOMs" testId="sbom-list">
            <Table>
              <thead><tr><th>SBOM</th><th>What it covers</th><th className="text-right">Components</th><th>Download</th></tr></thead>
              <tbody>
                {s.sboms.map((b) => (
                  <tr key={b.name}>
                    <td><code>{b.name}</code></td>
                    <td>{describe(b.name)}</td>
                    <td className="text-right tabular-nums">{b.components}</td>
                    <td>
                      <div className="flex flex-wrap gap-2">
                        {FORMATS.filter((f) => b.formats.includes(f.file)).map((f) => (
                          <a key={f.key} href={buildUrl(`/admin/supply-chain/sbom/${encodeURIComponent(b.name)}/${f.key}`)} download
                             className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-0.5 text-xs hover:bg-subtle">
                            <Download className="size-3" />{f.label}
                          </a>
                        ))}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </Card>

          <Card title="Known vulnerabilities (Grype)" testId="sbom-vulnerabilities">
            <Table>
              <thead><tr><th>SBOM</th>{SEVERITIES.map((v) => <th key={v} className="text-right">{v}</th>)}<th className="text-right">Critical with a fix</th></tr></thead>
              <tbody>
                {s.vulnerabilities.map((v) => (
                  <tr key={v.target}>
                    <td><code>{v.target}</code></td>
                    {SEVERITIES.map((k) => <td key={k} className="text-right tabular-nums">{v.counts[k] ?? 0}</td>)}
                    <td className="text-right tabular-nums">{v.critical_with_fix}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
            <p className="mt-2 text-xs text-muted">
              Most findings are Debian packages in the base images, and most of those have no fix yet. Rebuilding the images from
              updated base images (<code>make release-build</code>) removes the ones that do.
            </p>
          </Card>

          {s.fixable.length > 0 && (
            <Card title={`Critical and high findings that have a fix (${s.fixable.length})`}>
              <Table>
                <thead><tr><th>SBOM</th><th>ID</th><th>Severity</th><th>Package</th><th>Installed</th><th>Fixed in</th><th>Exception</th></tr></thead>
                <tbody>
                  {s.fixable.slice(0, 50).map((f) => (
                    <tr key={`${f.target}-${f.id}-${f.package}`}>
                      <td><code>{f.target}</code></td>
                      <td><code>{f.id}</code></td>
                      <td><Badge tone={f.severity === "Critical" ? "danger" : "warning"}>{f.severity}</Badge></td>
                      <td>{f.package}</td>
                      <td><code className="text-xs">{f.installed}</code></td>
                      <td><code className="text-xs">{f.fixed_in.join(", ")}</code></td>
                      <td>{f.excepted_until ? `until ${f.excepted_until}` : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </Table>
              {s.fixable.length > 50 && <p className="mt-2 text-xs text-muted">{s.fixable.length - 50} more in security/vulnerability-reports/SUMMARY.md.</p>}
            </Card>
          )}

          {s.exceptions.length > 0 && (
            <Card title="Recorded exceptions">
              <Table>
                <thead><tr><th>ID</th><th>Scope</th><th>Why</th><th>Owner</th><th>Expires</th></tr></thead>
                <tbody>{s.exceptions.map((e) => <tr key={`${e.id}-${e.scope}`}><td><code>{e.id}</code></td><td>{e.scope ?? "*"}</td><td className="text-xs">{e.justification}</td><td>{e.owner}</td><td>{e.expires}</td></tr>)}</tbody>
              </Table>
            </Card>
          )}
        </>
      )}

      {d.model_inventory.length > 0 && (
        <Card title="AI model inventory">
          <Table>
            <thead><tr><th>Model</th><th>Type</th><th>Revision</th><th>License</th><th>Weights</th></tr></thead>
            <tbody>
              {d.model_inventory.map((m) => (
                <tr key={m.name}>
                  <td>{m.name}</td>
                  <td className="text-xs">{m.type ?? "—"}</td>
                  <td><code className="text-xs">{m.revision ? m.revision.slice(0, 12) : "—"}</code></td>
                  <td>{m.license ?? "—"}</td>
                  <td className="text-xs">{m.weights?.format ? `${m.weights.format}${m.weights.sha256 ? ` · sha256 ${m.weights.sha256.slice(0, 12)}…` : ""}` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </Table>
          {d.generative_models_note && <p className="mt-2 text-xs text-muted">Language models: {d.generative_models_note}</p>}
        </Card>
      )}
      <p className="text-xs text-muted">
        These are the results of the last scan run on this server ({s ? s.generated_on : "none yet"}). To refresh them, run <code>{d.refresh_command}</code>.
      </p>
    </div>
  );
}
