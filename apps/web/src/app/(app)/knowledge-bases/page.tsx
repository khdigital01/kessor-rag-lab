"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useToast } from "@/components/toast";
import { Badge, Button, Checkbox, EmptyState, ErrorState, Field, InlineError, Input, LoadingBlock, Modal, PageHeader, Select, Table, Textarea } from "@/components/ui";
import { apiPost } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, fmtNumber } from "@/lib/format";
import { useKnowledgeBases } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import type { Classification, KnowledgeBase } from "@/lib/types";

const ACCESS = ["none", "read", "write", "manage"];

function CreateKb({ open, onClose }: { open: boolean; onClose: () => void }) {
  const t = useT();
  const toast = useToast();
  const qc = useQueryClient();
  const { allowedClassifications } = useAuth();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [classification, setClassification] = useState<Classification>("internal");
  const [visibility, setVisibility] = useState<"organization" | "restricted">("organization");
  const [autoPublish, setAutoPublish] = useState(false);
  const m = useMutation({
    mutationFn: () => apiPost<KnowledgeBase>("/knowledge-bases", { name, description: description || null, default_classification: classification, visibility, auto_publish: autoPublish }),
    onSuccess: (kb) => {
      qc.invalidateQueries({ queryKey: ["kbs"] });
      toast("success", `Created ${kb.name}`);
      setName("");
      setDescription("");
      onClose();
    },
  });
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Create knowledge base"
      testId="create-kb-dialog"
      footer={
        <>
          <Button onClick={onClose}>{t("Cancel")}</Button>
          <Button variant="primary" loading={m.isPending} disabled={name.trim().length < 2} onClick={() => m.mutate()} data-testid="create-kb-submit">
            {t("Create")}
          </Button>
        </>
      }
    >
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
        <Field label={t("Name")} htmlFor="kb-name">
          <Input id="kb-name" data-testid="kb-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required />
        </Field>
        <Field label={t("Description")} htmlFor="kb-desc">
          <Textarea id="kb-desc" rows={3} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Default classification" htmlFor="kb-class" hint="Cannot exceed your clearance">
            <Select id="kb-class" value={classification} onChange={(e) => setClassification(e.target.value as Classification)}>
              {allowedClassifications.map((c) => <option key={c} value={c}>{t(c)}</option>)}
            </Select>
          </Field>
          <Field label="Visibility" htmlFor="kb-vis" hint="Restricted: only explicit grants">
            <Select id="kb-vis" value={visibility} onChange={(e) => setVisibility(e.target.value as "organization" | "restricted")}>
              <option value="organization">Whole organization</option>
              <option value="restricted">Restricted</option>
            </Select>
          </Field>
        </div>
        <Checkbox label="Auto-publish (skip manual chunk review)" checked={autoPublish} onChange={setAutoPublish} />
        <InlineError error={m.error} />
      </form>
    </Modal>
  );
}

export default function KnowledgeBasesPage() {
  const t = useT();
  const { can } = useAuth();
  const q = useKnowledgeBases();
  const [open, setOpen] = useState(false);
  return (
    <div>
      <PageHeader
        title={t("Knowledge Bases")}
        description="Collections of documents with their own access grants and default classification."
        actions={can("knowledge.create") && <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setOpen(true)} data-testid="new-kb">Create knowledge base</Button>}
      />
      {q.isPending ? <LoadingBlock /> : q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : q.data.items.length === 0 ? (
        <EmptyState icon={<BookOpen className="size-8" />} title={t("No data yet")} description="Create a knowledge base to start uploading documents." />
      ) : (
        <div className="rounded-xl border border-border bg-surface">
          <Table>
            <thead>
              <tr><th>{t("Name")}</th><th>{t("Classification")}</th><th>Visibility</th><th>{t("Documents")}</th><th>Searchable chunks</th><th>Your access</th><th>{t("Updated")}</th></tr>
            </thead>
            <tbody>
              {q.data.items.map((kb) => (
                <tr key={kb.id} data-testid="kb-row">
                  <td>
                    <Link href={`/knowledge-bases/${kb.id}`} className="font-medium text-primary hover:underline">{kb.name}</Link>
                    {kb.description && <div className="max-w-md truncate text-xs text-muted">{kb.description}</div>}
                  </td>
                  <td>{t(kb.default_classification)}</td>
                  <td>{kb.visibility}{kb.auto_publish && <Badge tone="primary">auto-publish</Badge>}</td>
                  <td className="tabular-nums">{fmtNumber(kb.documents)} <span className="text-xs text-muted">({fmtNumber(kb.indexed_documents)} indexed)</span></td>
                  <td className="tabular-nums">{fmtNumber(kb.searchable_chunks)}</td>
                  <td>{ACCESS[kb.access_level ?? 0]}</td>
                  <td className="text-xs text-muted">{fmtDate(kb.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
      )}
      <CreateKb open={open} onClose={() => setOpen(false)} />
    </div>
  );
}
