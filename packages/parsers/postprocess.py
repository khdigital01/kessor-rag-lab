"""Post-extraction processing: language detection, sensitive-content scan, metadata."""
from __future__ import annotations

from security import sensitive
from shared.extracted import ExtractedDocument
from shared.text import detect_language, khmer_ratio


def enrich(doc: ExtractedDocument) -> ExtractedDocument:
    text = doc.text
    doc.metadata["language"] = detect_language(text)
    doc.metadata["khmer_ratio"] = round(khmer_ratio(text), 4)
    doc.metadata["char_count"] = len(text)
    doc.metadata["block_counts"] = _counts([b.type for b in doc.blocks])
    doc.metadata["section_count"] = len(doc.sections)
    doc.metadata["page_count"] = doc.metadata.get("page_count") or (len(doc.pages) or None)
    findings = sensitive.scan(text)
    doc.metadata["sensitive"] = sensitive.summarize(findings)
    doc.metadata["sensitive_spans"] = [[f.kind, f.start, f.end] for f in findings]
    if not text.strip():
        doc.warnings.append("No text could be extracted")
    return doc


def _counts(items: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return out
