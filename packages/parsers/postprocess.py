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


def require_extracted_text(doc: ExtractedDocument) -> None:
    """Refuse an extraction without any text instead of creating an empty "successful" document.

    Image-only (scanned) pages that were not OCR'd raise `ocr_required`; anything else without
    text raises `no_extractable_text`. Documents with some text and some unread scanned pages
    continue with a warning (see the PDF parser).
    """
    from security.file_validation import FileRejected

    if doc.text.strip():
        return
    scanned = doc.metadata.get("scanned_pages") or []
    if scanned:
        raise FileRejected("ocr_required", f"No extractable text: {len(scanned)} scanned page(s) need OCR, which is "
                                           "disabled (OCR_ENABLED) or over the page limit (MAX_OCR_PAGES)")
    raise FileRejected("no_extractable_text", "The document contains no extractable text")
