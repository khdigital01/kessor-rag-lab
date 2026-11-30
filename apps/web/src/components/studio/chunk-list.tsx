"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { Ban, Check, History, Info, Merge, Pencil, Split, Undo2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Badge, Button, Checkbox, Field, InlineError, Input, LoadingBlock, Modal, StatusPill, Textarea } from "@/components/ui";
import { apiGet, apiPatch, apiPost } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, shortId } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { ChunkSet, Revision } from "@/lib/types";
import type { ViewChunk } from "./model";

function RevisionsModal({ chunkId, onClose }: { chunkId: string; onClose: () => void }) {
  const t = useT();
  const q = useQuery({ queryKey: ["revisions", chunkId], queryFn: () => apiGet<Revision[]>(`/chunks/${chunkId}/revisions`) });
  return (
    <Modal open title={t("Revision history")} onClose={onClose} wide testId="revisions-dialog">
      {q.isPending ? <LoadingBlock /> : q.error ? <InlineError error={q.error} /> : (
        <ol className="space-y-3">
          {q.data.map((r) => (
            <li key={r.id} className="rounded-lg border border-border p-3">
              <div className="mb-1 flex flex-wrap items-center gap-2 text-xs">
                <strong>r{r.revision_number}</strong>
                <Badge>{r.change_type}</Badge>
                {r.is_current && <Badge tone="primary">current</Badge>}
                {r.is_published && <Badge tone="success">searchable</Badge>}
                {r.embedded ? <Badge tone="success">embedded</Badge> : <Badge>no vector</Badge>}
                <span className="text-muted">{r.token_count} tokens · {r.created_by_name ?? "system"} · {fmtDate(r.created_at)}</span>
                <code className="text-muted" title={r.content_checksum}>sha256 {r.content_checksum.slice(0, 12)}…</code>
              </div>
              {r.reason && <p className="mb-1 text-xs italic text-muted">{r.reason}</p>}
              <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-subtle p-2 text-xs">{r.content}</pre>
            </li>
          ))}
        </ol>
      )}
    </Modal>
  );
}

function MetadataModal({ chunk, onClose }: { chunk: ViewChunk; onClose: () => void }) {
  const t = useT();
  const data = chunk.chunk ?? { ...chunk, chunk: undefined };
  return (
    <Modal open title={`${t("Metadata")} · #${chunk.index + 1}`} onClose={onClose} wide testId="metadata-dialog">
      <div className="space-y-3 text-xs">
        {chunk.contextPrefix && (
          <div>
            <p className="mb-1 font-medium">Context prefix (embedded with the content)</p>
            <pre className="whitespace-pre-wrap rounded bg-subtle p-2">{chunk.contextPrefix}</pre>
          </div>
        )}
        <pre className="max-h-[60vh] overflow-auto rounded bg-subtle p-2">{JSON.stringify(data, null, 2)}</pre>
      </div>
    </Modal>
  );
}

interface Props {
  chunks: ViewChunk[];
  selected: string | null;
  onSelect: (key: string) => void;
  chunkSet: ChunkSet | null;
  preview: boolean;
  onChanged: () => void;
  onError: (e: unknown) => void;
}

export function ChunkList({ chunks, selected, onSelect, chunkSet, preview, onChanged, onError }: Props) {
  const t = useT();
  const { can } = useAuth();
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [reason, setReason] = useState("");
  const [removeNow, setRemoveNow] = useState(false);
  const [history, setHistory] = useState<string | null>(null);
  const [meta, setMeta] = useState<ViewChunk | null>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const refs = useRef<Record<string, HTMLLIElement | null>>({});
  const isDraft = chunkSet?.status === "draft";
  const editableSet = !preview && (chunkSet?.status === "draft" || chunkSet?.status === "published");

  useEffect(() => {
    if (selected) refs.current[selected]?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [selected]);

  const op = useMutation({
    mutationFn: async (fn: () => Promise<unknown>) => fn(),
    onSuccess: () => {
      setEditing(null);
      onChanged();
    },
    onError,
  });

  const startEdit = (c: ViewChunk) => {
    setEditing(c.key);
    setDraft(c.content);
    setReason("");
    setRemoveNow(false);
  };

  return (
    <>
      <ol className="space-y-2" data-testid="chunk-list" aria-label={t("Generated chunks")}>
        {chunks.map((c, i) => {
          const sel = c.key === selected;
          const next = chunks[i + 1];
          return (
            <li
              key={c.key}
              ref={(el) => { refs.current[c.key] = el; }}
              data-testid="chunk-card"
              data-chunk-id={c.key}
              data-review={c.review}
              className={clsx(
                "rounded-lg border bg-surface transition-colors",
                sel ? "border-primary ring-1 ring-primary" : "border-border",
                c.role === "child" && "ml-4",
                c.review === "excluded" && "opacity-60",
              )}
            >
              <button type="button" className="w-full p-3 text-left focus-visible:outline-2 focus-visible:outline-primary" onClick={() => onSelect(c.key)} aria-expanded={sel}>
                <div className="mb-1 flex flex-wrap items-center gap-1.5 text-xs">
                  <span className="font-semibold">#{c.index + 1}</span>
                  {c.role !== "standard" && <Badge tone="primary">{c.role}</Badge>}
                  {c.review && <StatusPill status={c.review} testId="chunk-review" />}
                  {c.embedding && c.role !== "parent" && <StatusPill status={c.embedding === "embedded" ? "embedded" : c.embedding} label={c.embedding.replace("_", " ")} />}
                  {c.searchable && <StatusPill status="searchable" />}
                  {c.duplicate && <Badge tone="warning">{c.duplicate} duplicate</Badge>}
                  {!!c.sensitive && <Badge tone="danger" title="Potentially sensitive content">sensitive</Badge>}
                  {(c.revisionCount ?? 1) > 1 && <Badge>r{c.revisionCount}</Badge>}
                </div>
                {c.headingPath.length > 0 && <div className="mb-1 truncate text-xs font-medium text-primary">{c.headingPath.join(" › ")}</div>}
                <p className={clsx("whitespace-pre-wrap break-words text-[13px] leading-relaxed", !sel && "line-clamp-3")} data-testid="chunk-content">{c.content}</p>
                <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-muted tabular-nums">
                  <span>{t("Page")} {c.page ?? "—"}{c.pageEnd && c.pageEnd !== c.page ? `–${c.pageEnd}` : ""}</span>
                  <span data-testid="chunk-tokens">{c.tokens} {t("Tokens").toLowerCase()}</span>
                  <span>{c.chars} chars</span>
                  <span>offsets {c.start ?? "—"}–{c.end ?? "—"}</span>
                  {c.embedTokens && <span>{c.embedTokens} embed tokens</span>}
                  {c.strategy && <span>{c.strategy}</span>}
                </div>
              </button>
              {sel && (
                <div className="border-t border-border p-3">
                  {editing === c.key && c.chunk ? (
                    <div className="space-y-2">
                      <Field label="Chunk content" htmlFor={`edit-${c.key}`} hint="Saving creates a new revision with a new checksum; it must be approved and re-embedded before search uses it.">
                        <Textarea id={`edit-${c.key}`} ref={editor} data-testid="chunk-editor" rows={Math.min(18, Math.max(6, Math.ceil(draft.length / 90)))} value={draft} onChange={(e) => setDraft(e.target.value)} />
                      </Field>
                      <Field label="Reason (optional, stored in the revision)" htmlFor={`reason-${c.key}`}>
                        <Input id={`reason-${c.key}`} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
                      </Field>
                      {chunkSet?.status === "published" && c.searchable && (
                        <Checkbox label="Stop serving the previous version immediately (content must be removed now)" checked={removeNow} onChange={setRemoveNow} />
                      )}
                      <div className="flex flex-wrap gap-2">
                        <Button size="sm" variant="primary" data-testid="chunk-save" loading={op.isPending} disabled={!draft.trim() || draft === c.content}
                          onClick={() => op.mutate(() => apiPatch(`/chunks/${c.key}`, { content: draft, reason: reason || null, remove_previous_immediately: removeNow }))}>
                          {t("Save")}
                        </Button>
                        <Button size="sm" icon={<Split className="size-3.5" />} disabled={!isDraft || draft !== c.content} title={!isDraft ? "Split and merge work on draft chunk sets" : "Place the cursor where the second chunk should start"}
                          onClick={() => {
                            const pos = editor.current?.selectionStart ?? 0;
                            if (pos <= 0 || pos >= c.content.length) return onError(new Error("Place the cursor inside the text where the second chunk should start."));
                            op.mutate(() => apiPost(`/chunks/${c.key}/split`, { position: pos }));
                          }}>
                          {t("Split here")}
                        </Button>
                        <Button size="sm" onClick={() => setEditing(null)}>{t("Cancel")}</Button>
                      </div>
                    </div>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {preview ? (
                        <p className="text-xs text-muted">{t("Preview (not saved)")}: regenerate draft chunks to edit and approve.</p>
                      ) : (
                        <>
                          {can("chunk.edit") && editableSet && <Button size="sm" icon={<Pencil className="size-3.5" />} data-testid="chunk-edit" onClick={() => startEdit(c)}>{t("Edit")}</Button>}
                          {can("chunk.approve") && editableSet && c.review !== "approved" && c.review !== "excluded" && (
                            <Button size="sm" variant="success" icon={<Check className="size-3.5" />} data-testid="chunk-approve" loading={op.isPending} onClick={() => op.mutate(() => apiPost(`/chunks/${c.key}/approve`))}>{t("Approve")}</Button>
                          )}
                          {can("chunk.edit") && editableSet && c.review !== "excluded" && (
                            <Button size="sm" icon={<Ban className="size-3.5" />} onClick={() => op.mutate(() => apiPost(`/chunks/${c.key}/exclude`))}>{t("Exclude")}</Button>
                          )}
                          {can("chunk.edit") && editableSet && c.review === "excluded" && (
                            <Button size="sm" icon={<Undo2 className="size-3.5" />} onClick={() => op.mutate(() => apiPost(`/chunks/${c.key}/restore`))}>{t("Restore")}</Button>
                          )}
                          {can("chunk.edit") && isDraft && next && next.role === c.role && (
                            <Button size="sm" icon={<Merge className="size-3.5" />} onClick={() => op.mutate(() => apiPost("/chunks/merge", { chunk_ids: [c.key, next.key] }))}>{t("Merge with next")}</Button>
                          )}
                          <Button size="sm" variant="ghost" icon={<History className="size-3.5" />} onClick={() => setHistory(c.key)}>{t("Revision history")}</Button>
                        </>
                      )}
                      <Button size="sm" variant="ghost" icon={<Info className="size-3.5" />} onClick={() => setMeta(c)}>{t("Metadata")}</Button>
                      {c.chunk && <code className="ml-auto self-center text-[11px] text-muted" title={c.key}>{shortId(c.key)}</code>}
                    </div>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ol>
      {history && <RevisionsModal chunkId={history} onClose={() => setHistory(null)} />}
      {meta && <MetadataModal chunk={meta} onClose={() => setMeta(null)} />}
    </>
  );
}
