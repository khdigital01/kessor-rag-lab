"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileText, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Button, Card, Field, InlineError, Input, PageHeader, Select, Tabs, Textarea } from "@/components/ui";
import { ApiError, apiPost, apiUpload } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtBytes } from "@/lib/format";
import { useKnowledgeBases } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import type { Classification, DocumentItem, Job } from "@/lib/types";

const ACCEPT = ".pdf,.docx,.xlsx,.txt,.md,.markdown,.html,.htm,.csv,.json";
type UploadResult = { document: DocumentItem; version: { id: string; version_number: number }; job: Job };

function UploadInner() {
  const t = useT();
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const { allowedClassifications } = useAuth();
  const kbs = useKnowledgeBases();
  const writable = (kbs.data?.items ?? []).filter((k) => (k.access_level ?? 0) >= 2 || k.visibility === "organization");
  const [tab, setTab] = useState<"file" | "article">("file");
  const [kbId, setKbId] = useState(params.get("kb") ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [drag, setDrag] = useState(false);
  const [title, setTitle] = useState("");
  const [classification, setClassification] = useState<Classification | "">("");
  const [body, setBody] = useState("");
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!kbId && writable.length) setKbId(writable[0].id);
  }, [kbId, writable]);

  const done = (r: UploadResult) => {
    qc.invalidateQueries({ queryKey: ["documents"] });
    router.push(`/documents/${r.document.id}`);
  };
  const upload = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.append("file", file as File);
      form.append("kb_id", kbId);
      if (title) form.append("title", title);
      if (classification) form.append("classification", classification);
      return apiUpload<UploadResult>("/documents/upload", form);
    },
    onSuccess: done,
  });
  const article = useMutation({
    mutationFn: () => apiPost<UploadResult>("/documents/articles", { kb_id: kbId, title, body, classification: classification || null }),
    onSuccess: done,
  });
  const err = tab === "file" ? upload.error : article.error;
  const dupId = err instanceof ApiError && err.code === "duplicate_document" ? (err.details as { document_id?: string })?.document_id : null;

  return (
    <div className="max-w-3xl">
      <PageHeader title={t("Upload document")} description="Files are validated, malware-scanned locally, stored privately, then extracted and chunked. Nothing leaves the deployment environment." />
      <Tabs label="Upload type" value={tab} onChange={setTab} tabs={[{ value: "file", label: "File upload" }, { value: "article", label: "Manual knowledge article" }]} />
      <Card>
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); (tab === "file" ? upload : article).mutate(); }}>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={t("Knowledge base")} htmlFor="up-kb">
              <Select id="up-kb" data-testid="upload-kb" value={kbId} onChange={(e) => setKbId(e.target.value)} required>
                {writable.length === 0 && <option value="">No writable knowledge base</option>}
                {writable.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
              </Select>
            </Field>
            <Field label={t("Classification")} htmlFor="up-class" hint="Defaults to the knowledge base classification; limited to your clearance">
              <Select id="up-class" value={classification} onChange={(e) => setClassification(e.target.value as Classification | "")}>
                <option value="">Knowledge base default</option>
                {allowedClassifications.map((c) => <option key={c} value={c}>{t(c)}</option>)}
              </Select>
            </Field>
          </div>
          <Field label={t("Title")} htmlFor="up-title" hint={tab === "file" ? "Optional; extracted from the document when empty" : undefined}>
            <Input id="up-title" data-testid="upload-title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} required={tab === "article"} />
          </Field>
          {tab === "file" ? (
            <div
              onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
              onDragLeave={() => setDrag(false)}
              onDrop={(e) => { e.preventDefault(); setDrag(false); if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0]); }}
              className={`flex flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed p-8 text-center ${drag ? "border-primary bg-primary/5" : "border-border"}`}
            >
              <Upload className="size-8 text-muted" aria-hidden />
              <p className="text-sm">Drag a file here, or</p>
              <input ref={input} id="up-file" data-testid="upload-file" type="file" accept={ACCEPT} className="sr-only" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
              <Button onClick={() => input.current?.click()}>Choose file</Button>
              <label htmlFor="up-file" className="text-xs text-muted">PDF, DOCX, XLSX, CSV, TXT, Markdown, HTML, JSON · max 25 MB</label>
              {file && <p className="flex items-center gap-1 text-sm font-medium" data-testid="upload-selected"><FileText className="size-4" />{file.name} · {fmtBytes(file.size)}</p>}
            </div>
          ) : (
            <Field label="Article body (Markdown)" htmlFor="up-body" hint="Use # headings so the chunker can keep sections together.">
              <Textarea id="up-body" rows={14} value={body} onChange={(e) => setBody(e.target.value)} required minLength={10} />
            </Field>
          )}
          {err && <InlineError error={err} />}
          {dupId && <p className="text-sm">Existing document: <Link className="text-primary hover:underline" href={`/documents/${dupId}`}>open it</Link></p>}
          <div className="flex gap-2">
            <Button type="submit" variant="primary" data-testid="upload-submit" loading={upload.isPending || article.isPending} disabled={!kbId || (tab === "file" ? !file : !title || body.length < 10)}>
              {tab === "file" ? t("Upload") : t("Create")}
            </Button>
            <Link href="/documents"><Button>{t("Cancel")}</Button></Link>
          </div>
        </form>
      </Card>
    </div>
  );
}

export default function UploadPage() {
  return (
    <Suspense>
      <UploadInner />
    </Suspense>
  );
}
