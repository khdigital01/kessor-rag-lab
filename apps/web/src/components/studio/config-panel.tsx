"use client";

import type { ChangeEvent } from "react";
import { Badge, Checkbox, Field, Input, Select } from "@/components/ui";
import { validateConfig } from "@/lib/chunking";
import { useT } from "@/lib/i18n";
import type { ChunkConfig, SavedConfig, Strategy } from "@/lib/types";

export function ConfigForm({ config, onChange, strategies, saved, onLoadSaved }: { config: ChunkConfig; onChange: (c: ChunkConfig) => void; strategies: Strategy[]; saved: SavedConfig[]; onLoadSaved: (c: SavedConfig) => void }) {
  const t = useT();
  const errors = validateConfig(config);
  const set = <K extends keyof ChunkConfig>(k: K, v: ChunkConfig[K]) => onChange({ ...config, [k]: v });
  const num = (k: keyof ChunkConfig) => (e: ChangeEvent<HTMLInputElement>) => set(k, (e.target.value === "" ? 0 : Number(e.target.value)) as never);
  const strategy = strategies.find((s) => s.key === config.strategy);
  return (
    <div className="space-y-3" data-testid="config-form">
      {saved.length > 0 && (
        <Field label="Saved configurations" htmlFor="cfg-saved">
          <Select id="cfg-saved" defaultValue="" onChange={(e) => { const c = saved.find((x) => x.id === e.target.value); if (c) onLoadSaved(c); }}>
            <option value="" disabled>Load…</option>
            {saved.map((c) => <option key={c.id} value={c.id}>{c.name}{c.is_default ? " (default)" : ""}</option>)}
          </Select>
        </Field>
      )}
      <Field label={t("Strategy")} htmlFor="cfg-strategy" hint={strategy?.description}>
        <Select id="cfg-strategy" data-testid="cfg-strategy" value={config.strategy} onChange={(e) => set("strategy", e.target.value)}>
          {strategies.map((s) => <option key={s.key} value={s.key}>{s.label}{s.default ? " (default)" : ""}</option>)}
        </Select>
      </Field>
      {strategy?.experimental && <Badge tone="warning">Experimental · uses the local embedding service</Badge>}
      <div className="grid grid-cols-2 gap-2">
        <Field label={t("Chunk size (tokens)")} htmlFor="cfg-size">
          <Input id="cfg-size" data-testid="cfg-size" type="number" min={1} max={8064} value={config.chunk_size} onChange={num("chunk_size")} />
        </Field>
        <Field label={t("Chunk overlap (tokens)")} htmlFor="cfg-overlap">
          <Input id="cfg-overlap" data-testid="cfg-overlap" type="number" min={0} value={config.chunk_overlap} onChange={num("chunk_overlap")} />
        </Field>
        <Field label={t("Minimum chunk size (tokens)")} htmlFor="cfg-min">
          <Input id="cfg-min" type="number" min={0} value={config.min_chunk_size} onChange={num("min_chunk_size")} />
        </Field>
        <Field label="Near-duplicate threshold" htmlFor="cfg-dup">
          <Input id="cfg-dup" type="number" min={0.5} max={1} step={0.01} value={config.near_duplicate_threshold} onChange={(e) => set("near_duplicate_threshold", Number(e.target.value))} />
        </Field>
      </div>
      {config.strategy === "parent_child" && (
        <div className="grid grid-cols-2 gap-2">
          <Field label="Parent size (tokens)" htmlFor="cfg-parent"><Input id="cfg-parent" type="number" min={1} value={config.parent_chunk_size} onChange={num("parent_chunk_size")} /></Field>
          <Field label="Child size (tokens)" htmlFor="cfg-child"><Input id="cfg-child" type="number" min={1} value={config.child_chunk_size} onChange={num("child_chunk_size")} /></Field>
        </div>
      )}
      {config.strategy === "table" && (
        <Field label="Rows per chunk (optional)" htmlFor="cfg-rows">
          <Input id="cfg-rows" type="number" min={1} value={config.rows_per_chunk ?? ""} onChange={(e) => set("rows_per_chunk", e.target.value === "" ? null : Number(e.target.value))} />
        </Field>
      )}
      {config.strategy === "semantic" && (
        <Field label="Semantic breakpoint percentile" htmlFor="cfg-sem">
          <Input id="cfg-sem" type="number" min={50} max={99} value={config.semantic_breakpoint_percentile} onChange={num("semantic_breakpoint_percentile")} />
        </Field>
      )}
      <fieldset className="space-y-1.5">
        <legend className="mb-1 text-sm font-medium">Options</legend>
        <Checkbox label="Preserve headings" checked={config.preserve_headings} onChange={(v) => set("preserve_headings", v)} />
        <Checkbox label="Preserve paragraphs" checked={config.preserve_paragraphs} onChange={(v) => set("preserve_paragraphs", v)} />
        <Checkbox label="Preserve table headers" checked={config.preserve_table_headers} onChange={(v) => set("preserve_table_headers", v)} />
        <Checkbox label="Include document title" checked={config.include_document_title} onChange={(v) => set("include_document_title", v)} />
        <Checkbox label="Include section title" checked={config.include_section_title} onChange={(v) => set("include_section_title", v)} />
        <Checkbox label="Remove empty chunks" checked={config.remove_empty} onChange={(v) => set("remove_empty", v)} />
        <Checkbox label="Duplicate detection" checked={config.detect_duplicates} onChange={(v) => set("detect_duplicates", v)} />
      </fieldset>
      {errors.length > 0 && (
        <ul role="alert" className="list-disc rounded-md border border-danger/30 bg-danger/5 py-2 pl-6 pr-2 text-xs text-danger" data-testid="config-errors">
          {errors.map((e) => <li key={e}>{e}</li>)}
        </ul>
      )}
      <p className="text-[11px] text-muted">Token counts use the BGE-M3 tokenizer (XLM-RoBERTa SentencePiece), not characters.</p>
    </div>
  );
}
