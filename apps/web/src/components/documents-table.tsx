"use client";

import Link from "next/link";
import { Badge, ProgressBar, StatusPill, Table } from "@/components/ui";
import { fmtBytes, fmtDate, fmtNumber } from "@/lib/format";
import { PROCESSING } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import type { DocumentItem } from "@/lib/types";

export function DocumentsTable({ items, kbNames }: { items: DocumentItem[]; kbNames?: Record<string, string> }) {
  const t = useT();
  return (
    <Table>
      <thead>
        <tr>
          <th>{t("Title")}</th>
          {kbNames && <th>{t("Knowledge base")}</th>}
          <th>{t("Status")}</th>
          <th>{t("Classification")}</th>
          <th>Lang</th>
          <th>Size</th>
          <th>Searchable</th>
          <th>{t("Updated")}</th>
        </tr>
      </thead>
      <tbody>
        {items.map((d) => (
          <tr key={d.id} data-testid="document-row" data-document-id={d.id} data-status={d.status}>
            <td className="max-w-sm">
              <Link href={`/documents/${d.id}`} className="font-medium text-primary hover:underline" data-testid="document-link">
                {d.title}
              </Link>
              <div className="flex flex-wrap items-center gap-1 text-xs text-muted">
                <span className="truncate">{d.original_filename}</span>
                {d.source_type !== "upload" && <Badge>{d.source_type}</Badge>}
                {d.sensitive_flags?.high_risk?.length ? <Badge tone="warning" title={d.sensitive_flags.high_risk.join(", ")}>sensitive</Badge> : null}
              </div>
            </td>
            {kbNames && <td className="text-xs">{kbNames[d.kb_id] ?? "—"}</td>}
            <td className="min-w-36">
              <StatusPill status={d.status} testId="document-status" />
              {PROCESSING.has(d.status) && d.progress < 100 && <div className="mt-1 w-28"><ProgressBar value={d.progress} label="progress" /></div>}
              {d.status_detail && <div className="mt-0.5 max-w-48 truncate text-xs text-muted" title={d.status_detail}>{d.status_detail}</div>}
            </td>
            <td><StatusPill status={d.classification} /></td>
            <td className="text-xs">{d.language ?? "—"}</td>
            <td className="text-xs tabular-nums">{fmtBytes(d.file_size)}</td>
            <td className="tabular-nums">{fmtNumber(d.searchable_chunks)}</td>
            <td className="whitespace-nowrap text-xs text-muted">{fmtDate(d.updated_at)}</td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
