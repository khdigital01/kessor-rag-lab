"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button, EmptyState, ErrorState, Input, LoadingBlock, PageHeader, Select, StatusPill, Table } from "@/components/ui";
import { apiGet } from "@/lib/api";
import { fmtDate, shortId } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { Page } from "@/lib/types";

interface AuditRow {
  id: string; action: string; outcome: string; actor_user_id: string | null; actor_email: string | null; actor_type: string;
  resource_type: string | null; resource_id: string | null; ip: string | null; request_id: string | null; details: Record<string, unknown>; created_at: string;
}

export default function AuditPage() {
  const t = useT();
  const [action, setAction] = useState("");
  const [outcome, setOutcome] = useState("");
  const [offset, setOffset] = useState(0);
  const q = useQuery({ queryKey: ["audit", action, outcome, offset], queryFn: () => apiGet<Page<AuditRow>>("/audit-events", { action: action || undefined, outcome: outcome || undefined, limit: 100, offset }) });
  return (
    <div>
      <PageHeader title={t("Audit log")} description="Append-only record of security-relevant actions. Details never contain document content or search text." />
      <div className="mb-3 flex flex-wrap gap-2">
        <div><label htmlFor="a-action" className="sr-only">Action prefix</label><Input id="a-action" placeholder="Action prefix, e.g. document." value={action} onChange={(e) => { setAction(e.target.value); setOffset(0); }} /></div>
        <div><label htmlFor="a-out" className="sr-only">Outcome</label>
          <Select id="a-out" value={outcome} onChange={(e) => { setOutcome(e.target.value); setOffset(0); }}><option value="">All outcomes</option><option value="success">success</option><option value="denied">denied</option><option value="failure">failure</option></Select></div>
      </div>
      {q.isPending ? <LoadingBlock rows={8} /> : q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : q.data.items.length === 0 ? <EmptyState title={t("No data yet")} /> : (
        <div className="rounded-xl border border-border bg-surface">
          <Table>
            <thead><tr><th>When</th><th>Action</th><th>Outcome</th><th>Actor</th><th>Resource</th><th>Details</th><th>IP / request</th></tr></thead>
            <tbody>
              {q.data.items.map((e) => (
                <tr key={e.id}>
                  <td className="whitespace-nowrap text-xs">{fmtDate(e.created_at)}</td>
                  <td><code className="text-xs">{e.action}</code></td>
                  <td><StatusPill status={e.outcome === "success" ? "ok" : "error"} label={e.outcome} /></td>
                  <td className="text-xs">{e.actor_email ?? e.actor_type}</td>
                  <td className="text-xs">{e.resource_type} {shortId(e.resource_id)}</td>
                  <td className="max-w-xs truncate text-xs text-muted" title={JSON.stringify(e.details)}>{JSON.stringify(e.details)}</td>
                  <td className="text-xs text-muted">{e.ip}<div>{e.request_id?.slice(0, 12)}</div></td>
                </tr>
              ))}
            </tbody>
          </Table>
          <div className="flex justify-between px-3 py-2 text-xs text-muted">
            <span>{offset + 1}–{offset + q.data.items.length} / {q.data.total}</span>
            <div className="flex gap-2"><Button size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 100))}>Previous</Button><Button size="sm" disabled={offset + 100 >= q.data.total} onClick={() => setOffset(offset + 100)}>Next</Button></div>
          </div>
        </div>
      )}
    </div>
  );
}
