"use client";

import clsx from "clsx";
import { ChevronDown, ChevronUp } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Badge, Input, Select } from "@/components/ui";
import { findAll, segments } from "@/lib/chunking";
import { useT } from "@/lib/i18n";
import type { ExtractedText } from "@/lib/types";

/** Extracted text with page navigation, section tree, in-document search and chunk highlight. */
export function DocumentText({ data, highlight, className, maxHeight = "70vh" }: { data: ExtractedText; highlight: [number, number] | null; className?: string; maxHeight?: string }) {
  const t = useT();
  const scroller = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const [matchIndex, setMatchIndex] = useState(0);
  const matches = useMemo(() => findAll(data.text, query.trim()), [data.text, query]);
  const match = matches.length ? matches[Math.min(matchIndex, matches.length - 1)] : null;

  const anchors = useMemo(() => {
    const a = new Set<number>();
    data.pages.forEach((p) => a.add(p.start));
    data.sections.forEach((s) => a.add(s.start));
    return [...a];
  }, [data.pages, data.sections]);
  const pageStarts = useMemo(() => new Map(data.pages.map((p) => [p.start, p.page])), [data.pages]);
  const segs = useMemo(() => segments(data.text.length, anchors, highlight, match), [data.text.length, anchors, highlight, match]);

  const scrollTo = (offset: number) => {
    const root = scroller.current;
    if (!root) return;
    const spans = Array.from(root.querySelectorAll<HTMLElement>("[data-start]"));
    let target: HTMLElement | null = null;
    for (const s of spans) {
      if (Number(s.dataset.start) <= offset) target = s;
      else break;
    }
    if (target) {
      const top = target.offsetTop - root.offsetTop - 24;
      root.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
    }
  };

  useEffect(() => {
    if (highlight) scrollTo(highlight[0]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [highlight?.[0], highlight?.[1]]);
  useEffect(() => {
    if (match) scrollTo(match[0]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [match?.[0]]);

  return (
    <div className={clsx("flex min-h-0 flex-col gap-2", className)}>
      <div className="flex flex-wrap items-center gap-2">
        <label className="sr-only" htmlFor="doc-search">{t("Search within document")}</label>
        <Input id="doc-search" data-testid="doc-search" className="min-w-0 flex-1 py-1.5" placeholder={t("Search within document")} value={query} onChange={(e) => { setQuery(e.target.value); setMatchIndex(0); }} />
        {query && (
          <span className="flex items-center gap-1 text-xs text-muted" aria-live="polite">
            {matches.length ? `${Math.min(matchIndex, matches.length - 1) + 1}/${matches.length}` : "0"}
            <button type="button" className="rounded p-1 hover:bg-subtle" aria-label="Previous match" onClick={() => setMatchIndex((i) => (i - 1 + matches.length) % Math.max(1, matches.length))}><ChevronUp className="size-3.5" /></button>
            <button type="button" className="rounded p-1 hover:bg-subtle" aria-label="Next match" onClick={() => setMatchIndex((i) => (i + 1) % Math.max(1, matches.length))}><ChevronDown className="size-3.5" /></button>
          </span>
        )}
        {data.pages.length > 0 && (
          <Select aria-label={t("Page")} className="w-28 py-1.5" defaultValue="" onChange={(e) => { const p = data.pages.find((x) => String(x.page) === e.target.value); if (p) scrollTo(p.start); }}>
            <option value="" disabled>{t("Page")}…</option>
            {data.pages.map((p) => <option key={p.page} value={p.page}>{t("Page")} {p.page}{p.ocr ? " (OCR)" : ""}</option>)}
          </Select>
        )}
      </div>
      {data.sections.filter((s) => s.heading).length > 0 && (
        <details className="rounded-md border border-border px-2 py-1 text-sm" open>
          <summary className="cursor-pointer text-xs font-medium text-muted">{t("Sections")} ({data.sections.filter((s) => s.heading).length})</summary>
          <ul className="mt-1 max-h-40 overflow-auto" data-testid="section-tree">
            {data.sections.filter((s) => s.heading).map((s, i) => (
              <li key={i}>
                <button type="button" className={clsx("w-full truncate rounded px-1 py-0.5 text-left text-xs hover:bg-subtle", highlight && s.start <= highlight[0] && highlight[0] < s.end && "text-primary")} style={{ paddingLeft: `${Math.max(0, s.level - 1) * 12 + 4}px` }} onClick={() => scrollTo(s.start)}>
                  {s.heading}{s.page_start ? <span className="ml-1 text-muted">p.{s.page_start}</span> : null}
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
      {data.warnings.length > 0 && (
        <div className="flex flex-wrap gap-1">{data.warnings.slice(0, 4).map((w, i) => <Badge key={i} tone="warning">{w}</Badge>)}</div>
      )}
      <div ref={scroller} className="doc-text relative min-h-0 overflow-auto rounded-md border border-border bg-bg p-3" style={{ maxHeight }} data-testid="document-text" tabIndex={0} aria-label={t("Extracted text")}>
        {segs.map((s) => (
          <span key={s.start} data-start={s.anchor || s.highlight || s.match ? s.start : undefined} className={clsx(s.highlight && "hl-chunk", s.match && "hl-match")} data-testid={s.highlight ? "chunk-highlight" : undefined}>
            {pageStarts.has(s.start) && <span className="my-1 block select-none border-t border-dashed border-border pt-1 text-[11px] text-muted" aria-hidden>— {t("Page")} {pageStarts.get(s.start)} —{"\n"}</span>}
            {data.text.slice(s.start, s.end)}
          </span>
        ))}
      </div>
    </div>
  );
}
