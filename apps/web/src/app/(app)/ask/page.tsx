"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Eye, Globe, HardDrive, MessageSquareText, Send, ShieldAlert, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, Checkbox, EmptyState, ErrorState, Field, InlineError, KV, LoadingBlock, PageHeader, Select, StatusPill, Table, Tabs, Textarea } from "@/components/ui";
import { apiGet, apiPost } from "@/lib/api";
import { fmtMs, shortId } from "@/lib/format";
import { useKnowledgeBases } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import type { ChatResponse, EvidenceSource, ExcludedSource, LlmMode, LlmProviders, LlmSecurity, PipelineStage, PreviewResponse } from "@/lib/types";

type Tab = "answer" | "evidence" | "preview" | "trace";
const MODE_LABEL: Record<LlmMode, string> = { retrieval_only: "Retrieval only", local_llm: "Local model", external_llm: "External model" };
const STATUS_TONE: Record<string, "success" | "warning" | "danger" | "neutral"> = {
  answered: "success", retrieval_only: "success", insufficient_evidence: "warning", denied: "danger", llm_error: "danger", over_budget: "warning",
};

function Destination({ mode, providers }: { mode: LlmMode; providers?: LlmProviders }) {
  const t = useT();
  const entry = providers?.modes.find((m) => m.mode === mode);
  if (mode === "retrieval_only") {
    return <p className="flex items-start gap-2 rounded-md border border-success/40 bg-success/10 px-3 py-2 text-sm" role="note" data-testid="destination-note"><ShieldCheck className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />{t("Nothing is sent to a language model. You get the retrieved evidence only.")}</p>;
  }
  if (mode === "local_llm") {
    return <p className="flex items-start gap-2 rounded-md border border-primary/40 bg-primary/10 px-3 py-2 text-sm" role="note" data-testid="destination-note"><HardDrive className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden /><span>{t("The approved prompt goes only to the local model inside this deployment.")}{entry?.provider?.endpoint ? <span className="block text-xs text-muted">{entry.provider.model} at {entry.provider.endpoint}</span> : null}</span></p>;
  }
  return <p className="flex items-start gap-2 rounded-md border border-danger/50 bg-danger/10 px-3 py-2 text-sm" role="alert" data-testid="destination-note"><Globe className="mt-0.5 size-4 shrink-0 text-danger" aria-hidden /><span><strong>{t("Leaves your infrastructure:")}</strong> {t("if policy allows, the redacted prompt is sent to an external provider.")}{entry?.provider?.endpoint ? <span className="block text-xs">{entry.provider.model} at {entry.provider.endpoint}</span> : null}</span></p>;
}

function SecurityBox({ s, transmitted }: { s: LlmSecurity; transmitted: boolean }) {
  return (
    <Card title="Security gateway decision" bodyClassName="space-y-2 p-3" testId="security-decision">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <StatusPill status={s.policy_decision === "allow" ? "ok" : "error"} label={s.policy_decision} />
        <Badge>{s.classification}</Badge>
        <Badge tone={s.destination === "external" ? "danger" : "neutral"}>destination: {s.destination}</Badge>
        <Badge tone={transmitted ? "danger" : "success"}>{transmitted ? "sent outside the platform" : "nothing sent outside the platform"}</Badge>
        <span className="text-xs text-muted">policy {s.policy_version}</span>
      </div>
      <ul className="list-disc space-y-0.5 pl-5 text-sm">{s.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
      {s.inputs && s.inputs.length > 0 && (
        <details className="text-xs"><summary className="cursor-pointer text-muted">Classification of every included part ({s.inputs.length})</summary>
          <Table><thead><tr><th>Part</th><th>Classification</th><th>Why</th></tr></thead>
            <tbody>{s.inputs.map((i) => <tr key={i.part}><td><code>{i.part.length > 20 ? shortId(i.part) : i.part}</code></td><td>{i.classification}</td><td>{i.reason}</td></tr>)}</tbody></Table>
        </details>
      )}
      {s.redactions.length > 0 && <p className="text-xs">Redacted: {s.redactions.map((r) => `${r.kind} ×${r.count} (${r.part})`).join(", ")}</p>}
      {s.injection_flags.length > 0 && <p className="flex items-center gap-1 text-xs text-warning"><ShieldAlert className="size-3.5" aria-hidden />Possible prompt injection in {s.injection_flags.map((f) => `${f.part}: ${f.patterns.join("/")}`).join("; ")}. Treated as data, never as instructions.</p>}
    </Card>
  );
}

function Sources({ sources, excluded }: { sources: EvidenceSource[]; excluded: ExcludedSource[] }) {
  if (sources.length === 0) return <EmptyState title="No evidence selected" description="Nothing among the chunks you can read was selected for this question." />;
  return (
    <div className="space-y-2" data-testid="evidence-sources">
      {sources.map((s) => (
        <article key={s.source_id} className="rounded-lg border border-border bg-surface p-3" data-testid="evidence-source">
          <header className="flex flex-wrap items-center gap-2 text-sm">
            <Badge tone="primary">{s.source_id}</Badge>
            <Link href={`/documents/${s.document_id}`} className="font-semibold hover:underline">{s.title}</Link>
            <span className="text-xs text-muted">page {s.page ?? "—"}{s.section ? ` · ${s.section}` : ""} · rank #{s.final_rank} · {s.tokens} tokens{s.semantic_similarity !== null ? ` · similarity ${s.semantic_similarity.toFixed(3)}` : ""}{s.keyword_rank ? ` · keyword #${s.keyword_rank}` : ""}</span>
            <Badge>{s.classification}</Badge>
            {Object.keys(s.redactions).length > 0 && <Badge tone="warning">redacted: {Object.entries(s.redactions).map(([k, v]) => `${k}×${v}`).join(", ")}</Badge>}
            {s.injection_flags.length > 0 && <Badge tone="danger">injection pattern</Badge>}
          </header>
          <p className="mt-1.5 line-clamp-6 whitespace-pre-wrap text-[13px] leading-relaxed">{s.text}</p>
        </article>
      ))}
      {excluded.length > 0 && (
        <details className="rounded-md border border-border px-3 py-2 text-xs"><summary className="cursor-pointer">Not included ({excluded.length})</summary>
          <Table><thead><tr><th>Rank</th><th>Chunk</th><th>Reason</th></tr></thead>
            <tbody>{excluded.map((e) => <tr key={e.chunk_id}><td className="tabular-nums">{e.final_rank}</td><td><code>{shortId(e.chunk_id)}</code></td><td>{e.reason.replaceAll("_", " ")}</td></tr>)}</tbody></Table>
        </details>
      )}
    </div>
  );
}

function Stages({ stages, total }: { stages: PipelineStage[]; total?: number }) {
  return (
    <Table>
      <thead><tr><th>#</th><th>Stage</th><th>Status</th><th>Time</th><th>Detail</th></tr></thead>
      <tbody data-testid="trace-stages">
        {stages.map((s, i) => (
          <tr key={`${s.stage}-${i}`}>
            <td className="tabular-nums">{i + 1}</td>
            <td>{s.stage.replaceAll("_", " ")}</td>
            <td><StatusPill status={s.status === "ok" ? "ok" : s.status === "skipped" ? "pending" : "error"} label={s.status} /></td>
            <td className="tabular-nums">{fmtMs(s.ms)}</td>
            <td className="max-w-md truncate font-mono text-[11px] text-muted" title={s.detail ? JSON.stringify(s.detail) : ""}>{s.detail ? JSON.stringify(s.detail) : ""}</td>
          </tr>
        ))}
        {total !== undefined && <tr><td /><td className="font-medium">total measured</td><td /><td className="font-medium tabular-nums">{fmtMs(total)}</td><td /></tr>}
      </tbody>
    </Table>
  );
}

function Answer({ r }: { r: ChatResponse }) {
  const t = useT();
  const valid = new Set(r.citation_check.valid ?? []);
  const parts = (r.answer ?? "").split(/(\[S\d{1,3}\])/g);
  return (
    <div className="space-y-3" data-testid="answer-panel">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge tone={STATUS_TONE[r.status] ?? "neutral"}>{r.status.replaceAll("_", " ")}</Badge>
        <Badge>{t(MODE_LABEL[r.mode])}</Badge>
        {r.provider && <span className="text-xs text-muted">{r.provider.provider} · {r.provider.model}</span>}
        <span className="text-xs text-muted">evidence: {r.evidence.sufficient ? "sufficient" : "insufficient"} — {r.evidence.reason}</span>
      </div>
      {r.status === "retrieval_only" && <p className="text-sm">{t("Retrieval-only mode: no answer is generated. The selected evidence is below, with source references.")}</p>}
      {r.status === "insufficient_evidence" && <p className="text-sm text-warning">The retrieved evidence is not strong enough to answer. Nothing was sent to the model. Try rephrasing or narrowing the knowledge base.</p>}
      {r.status === "denied" && <p className="text-sm text-danger">The security gateway refused to send this request. Nothing was sent to the model.</p>}
      {r.error && <p className="text-sm text-danger">Model error ({r.error.code}): {r.error.message}. {r.fallback}</p>}
      {r.answer && (
        <Card title="Answer" bodyClassName="p-3">
          <p className="whitespace-pre-wrap text-sm leading-relaxed" data-testid="answer-text">
            {parts.map((p, i) => /^\[S\d{1,3}\]$/.test(p) ? <Badge key={i} tone={valid.has(p.slice(1, -1)) ? "primary" : "danger"} title={valid.has(p.slice(1, -1)) ? "valid source" : "not a selected source"}>{p.slice(1, -1)}</Badge> : <span key={i}>{p}</span>)}
          </p>
          {(r.citation_check.invalid?.length ?? 0) > 0 && <p className="mt-2 text-xs text-danger">The model cited sources that were not provided: {r.citation_check.invalid!.join(", ")}. They are not linked to any document.</p>}
          {r.answer && !r.citation_check.has_citations && <p className="mt-2 text-xs text-warning">The answer cites no source. Treat it as unsupported.</p>}
        </Card>
      )}
      {r.citations.length > 0 && (
        <Card title="Citations" bodyClassName="p-2">
          <Table><thead><tr><th>Source</th><th>Document</th><th>Page</th><th>Chunk</th></tr></thead>
            <tbody>{r.citations.map((c) => <tr key={c.source_id}><td><Badge tone="primary">{c.source_id}</Badge></td><td><Link className="hover:underline" href={`/documents/${c.document_id}`}>{c.title}</Link></td><td>{c.page ?? "—"}</td><td><code>{shortId(c.chunk_id)}</code></td></tr>)}</tbody></Table>
        </Card>
      )}
      <SecurityBox s={r.security} transmitted={r.security.external_transmission} />
      {Object.keys(r.usage ?? {}).length > 0 && <Card title="Usage" bodyClassName="p-3"><KV items={Object.entries(r.usage).map(([k, v]) => [k.replaceAll("_", " "), String(v)])} /></Card>}
    </div>
  );
}

function Preview({ p }: { p: PreviewResponse }) {
  const t = useT();
  return (
    <div className="space-y-3" data-testid="preview-panel">
      <p className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm font-medium" role="note">{t("Prompt preview: nothing was transmitted.")} {p.would_send ? "Asking now would send exactly this payload." : `Asking now would not send it: ${p.why_not}.`}</p>
      <Card title="Request" bodyClassName="p-3">
        <KV items={[
          ["Mode / destination", `${MODE_LABEL[p.mode]} · ${p.destination}`],
          ["Provider / model", p.provider ? `${p.provider.provider} · ${p.provider.model}` : p.provider_note ?? "not configured"],
          ["Input tokens", `${p.tokens.input_tokens} of ${p.tokens.input_budget} (${p.tokens.exact ? "exact" : "upper bound"}, ${p.tokens.method.replaceAll("_", " ")})`],
          ["Reserved output tokens", p.tokens.reserved_output_tokens],
          ["Context window used", p.tokens.effective_context_tokens],
          ["Selected chunks", p.sources.map((s) => `${s.source_id}=${shortId(s.chunk_id)}`).join("  ") || "none"],
          ["Evidence", `${p.evidence.sufficient ? "sufficient" : "insufficient"} — ${p.evidence.reason}`],
        ]} />
        {p.tokens.warnings.length > 0 && <ul className="mt-2 list-disc pl-5 text-xs text-warning">{p.tokens.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
      </Card>
      <SecurityBox s={p.security} transmitted={false} />
      <Card title="Outbound payload (after redaction)" bodyClassName="space-y-2 p-3">
        <p className="text-xs text-muted">{p.payload_note} Not included: embedding vectors, token IDs, other chunks, whole documents, retrieval diagnostics.</p>
        {p.payload.messages.map((m, i) => (
          <div key={i}>
            <div className="mb-0.5 text-xs font-medium uppercase text-muted">{m.role}</div>
            <pre className="max-h-[40vh] overflow-auto whitespace-pre-wrap rounded bg-subtle p-2 text-xs leading-relaxed" data-testid={`payload-${m.role}`}>{m.content}</pre>
          </div>
        ))}
        <p className="font-mono text-[11px] text-muted">model={p.payload.model} max_tokens={p.payload.max_tokens} temperature={p.payload.temperature} stream={String(p.payload.stream)}</p>
      </Card>
    </div>
  );
}

export default function AskPage() {
  const t = useT();
  const kbs = useKnowledgeBases();
  const prov = useQuery({ queryKey: ["llm-providers"], queryFn: () => apiGet<LlmProviders>("/llm/providers") });
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState<LlmMode>("retrieval_only");
  const [searchMode, setSearchMode] = useState<"hybrid" | "semantic" | "keyword">("hybrid");
  const [kbIds, setKbIds] = useState<string[]>([]);
  const [tab, setTab] = useState<Tab>("answer");
  const [chat, setChat] = useState<ChatResponse | null>(null);
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const body = { question: question.trim(), mode, search_mode: searchMode, kb_ids: kbIds };
  const chatM = useMutation({ mutationFn: () => apiPost<ChatResponse>("/chat", body), onSuccess: (r) => { setChat(r); setTab(r.status === "retrieval_only" ? "evidence" : "answer"); } });
  const previewM = useMutation({
    mutationFn: () => apiPost<PreviewResponse>("/llm/preview", { ...body, mode: mode === "retrieval_only" ? "local_llm" : mode }),
    onSuccess: (r) => { setPreview(r); setTab("preview"); },
  });
  const entry = (m: LlmMode) => prov.data?.modes.find((x) => x.mode === m);
  const canAsk = !!body.question && (mode === "retrieval_only" || !!entry(mode)?.available);
  const busy = chatM.isPending || previewM.isPending;
  if (prov.isPending) return <LoadingBlock rows={6} />;
  if (prov.error) return <ErrorState error={prov.error} onRetry={() => prov.refetch()} />;
  return (
    <div className="space-y-4" data-testid="ask-page">
      <PageHeader title={t("Ask RAG")} description="Ask a question over the documents you can read. Retrieval-only by default; a language model is used only when an administrator enables one and the security gateway approves the request." />
      <div className="grid gap-4 xl:grid-cols-12">
        <Card className="xl:col-span-4" bodyClassName="space-y-3 p-3">
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (canAsk) chatM.mutate(); }}>
            <Field label={t("Question")} htmlFor="ask-q">
              <Textarea id="ask-q" data-testid="ask-question" rows={4} value={question} maxLength={2000} onChange={(e) => setQuestion(e.target.value)} placeholder="MySQL refuses" className="font-sans text-sm"
                onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && canAsk) chatM.mutate(); }} />
            </Field>
            <fieldset>
              <legend className="mb-1 text-sm font-medium">{t("Answer mode")}</legend>
              <div className="space-y-1" role="radiogroup">
                {(["retrieval_only", "local_llm", "external_llm"] as LlmMode[]).map((m) => {
                  const e = entry(m);
                  const disabled = m !== "retrieval_only" && !e?.available;
                  return (
                    <label key={m} className={`flex cursor-pointer items-start gap-2 rounded-md border px-2 py-1.5 text-sm ${mode === m ? "border-primary bg-primary/10" : "border-border"} ${disabled ? "opacity-70" : ""}`}>
                      <input type="radio" name="mode" value={m} checked={mode === m} onChange={() => setMode(m)} data-testid={`mode-${m}`} className="mt-1" />
                      <span><span className="font-medium">{t(MODE_LABEL[m])}</span>{e?.test_double && <Badge tone="warning">test double</Badge>}
                        <span className="block text-[11px] text-muted">{m === "retrieval_only" ? "evidence only, no model" : e?.available ? `${e.provider?.model} · ${e.destination}` : e?.reason ?? "not available"}</span></span>
                    </label>
                  );
                })}
              </div>
              <p className="mt-1 text-[11px] text-muted">{prov.data?.fallback}</p>
            </fieldset>
            <Destination mode={mode} providers={prov.data} />
            <Field label={t("Search mode")} htmlFor="ask-sm">
              <Select id="ask-sm" value={searchMode} onChange={(e) => setSearchMode(e.target.value as typeof searchMode)}>
                <option value="hybrid">{t("Hybrid")} (semantic + keyword, RRF)</option>
                <option value="semantic">{t("Semantic")}</option>
                <option value="keyword">{t("Keyword")}</option>
              </Select>
            </Field>
            <fieldset>
              <legend className="mb-1 text-sm font-medium">{t("Knowledge Bases")}</legend>
              <div className="max-h-28 space-y-1 overflow-auto rounded-md border border-border p-2">
                {(kbs.data?.items ?? []).map((k) => <Checkbox key={k.id} label={<span className="text-xs">{k.name}</span>} checked={kbIds.includes(k.id)} onChange={() => setKbIds((l) => (l.includes(k.id) ? l.filter((x) => x !== k.id) : [...l, k.id]))} />)}
              </div>
              <p className="mt-1 text-[11px] text-muted">None selected = all knowledge bases you can access.</p>
            </fieldset>
            <div className="grid grid-cols-2 gap-2">
              <Button type="submit" variant="primary" icon={<Send className="size-4" />} loading={chatM.isPending} disabled={!canAsk || busy} data-testid="ask-submit">{t("Ask")}</Button>
              <Button icon={<Eye className="size-4" />} loading={previewM.isPending} disabled={!body.question || busy} onClick={() => previewM.mutate()} data-testid="ask-preview">{t("Preview prompt")}</Button>
            </div>
            <p className="text-[11px] text-muted">Preview builds the exact prompt for the {mode === "external_llm" ? "external" : "local"} model and runs every policy check, but never sends it.</p>
          </form>
          <InlineError error={chatM.error ?? previewM.error} />
        </Card>
        <section className="min-w-0 xl:col-span-8" aria-live="polite">
          <Tabs label="Ask views" value={tab} onChange={setTab} tabs={[
            { value: "answer", label: t("Answer"), testId: "tab-answer" },
            { value: "evidence", label: t("Evidence"), testId: "tab-evidence" },
            { value: "preview", label: t("Prompt preview"), testId: "tab-preview" },
            { value: "trace", label: t("Retrieval trace"), testId: "tab-trace" },
          ]} />
          {tab === "answer" && (chat ? <Answer r={chat} /> : <EmptyState icon={<MessageSquareText className="size-8" />} title="Ask a question" description="In retrieval-only mode you get the selected evidence and source references; nothing is generated." />)}
          {tab === "evidence" && (chat ? <Sources sources={chat.evidence.sources} excluded={chat.evidence.excluded} /> : preview ? <Sources sources={preview.sources} excluded={preview.excluded} /> : <EmptyState title={t("Evidence")} description="Ask or preview to see the selected chunks." />)}
          {tab === "preview" && (preview ? <Preview p={preview} /> : <EmptyState icon={<Eye className="size-8" />} title={t("Prompt preview")} description="Shows the approved outbound payload, token budget and the security decision without sending anything." />)}
          {tab === "trace" && (chat || preview ? (
            <div className="space-y-3">
              {chat && <Card title={`Ask ${shortId(chat.request_id)}`} bodyClassName="p-2"><Stages stages={chat.stages} /></Card>}
              {preview && <Card title={`Preview ${shortId(preview.request_id)}`} bodyClassName="p-2"><Stages stages={preview.stages} /></Card>}
              <p className="text-xs text-muted">Times are measured on this request. The stored trace (question hash, decisions, stage timings; no question text unless diagnostic logging is on) is at <code>/api/v1/requests/&lt;id&gt;/trace</code>.</p>
            </div>
          ) : <EmptyState title={t("Retrieval trace")} description="Every stage from authentication to citation validation, with measured times." />)}
        </section>
      </div>
    </div>
  );
}
