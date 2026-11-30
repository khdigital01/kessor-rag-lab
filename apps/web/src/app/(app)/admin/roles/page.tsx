"use client";

import { useQuery } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { ErrorState, LoadingBlock, PageHeader, Table } from "@/components/ui";
import { apiGet } from "@/lib/api";
import { useT } from "@/lib/i18n";
import type { RolesResponse } from "@/lib/types";

export default function RolesPage() {
  const t = useT();
  const q = useQuery({ queryKey: ["roles"], queryFn: () => apiGet<RolesResponse>("/admin/roles") });
  if (q.isPending) return <LoadingBlock rows={8} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const { roles, permissions, note } = q.data;
  return (
    <div>
      <PageHeader title={t("Roles")} description={note} />
      <div className="rounded-xl border border-border bg-surface">
        <Table>
          <thead>
            <tr>
              <th>Permission</th>
              {roles.map((r) => <th key={r.key} className="!normal-case" title={r.description ?? ""}>{r.name}</th>)}
            </tr>
          </thead>
          <tbody>
            {permissions.map((p) => (
              <tr key={p.key}>
                <td><code className="text-xs">{p.key}</code><div className="text-xs text-muted">{p.description}</div></td>
                {roles.map((r) => (
                  <td key={r.key} className="text-center">
                    {r.permissions.includes(p.key) ? <Check className="mx-auto size-4 text-success" aria-label="granted" /> : <span className="sr-only">not granted</span>}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
    </div>
  );
}
