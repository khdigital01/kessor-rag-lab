"""PDF parser: per-page text with page numbers, font-size based heading detection, list
detection and local Tesseract OCR for scanned pages (English + Khmer)."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from shared.extracted import DocumentBuilder, ExtractedDocument

from .base import ParseError, ParseOptions

BULLET = re.compile(r"^\s*(?:[•●▪◦\-–*]|\d+[.)])\s+")
MIN_TEXT_CHARS = 25
CID = re.compile(r"\(cid:(\d+)\)")
BULLET_CIDS = {"127", "149", "183", "8226", "108"}
UNMAPPED_RATIO_FOR_OCR = 0.2


def clean_cids(text: str) -> tuple[str, int]:
    """Glyphs without a Unicode mapping are emitted by pdfminer as (cid:N). Known bullet glyphs
    become '•'; other unmapped glyphs are dropped and counted."""
    unmapped = 0

    def repl(m: re.Match) -> str:
        nonlocal unmapped
        if m.group(1) in BULLET_CIDS:
            return "•"
        unmapped += 1
        return ""

    return CID.sub(repl, text), unmapped


_DIGITS = re.compile(r"\d+")
EDGE_LINES = 2           # lines at the top and at the bottom of a page that can be a header/footer
REPEAT_MIN_PAGES = 3
REPEAT_MIN_SHARE = 0.6


SHORT_LINE_WORDS = 8     # only short lines (page numbers, dates, running titles) are compared with numbers masked


def _edge_key(text: str) -> str:
    """Comparison key: case and spacing ignored; numbers masked only in short lines, so
    'Page 3 of 9' matches 'Page 4 of 9' but numbered body sentences stay distinct."""
    norm = " ".join(text.lower().split())
    return _DIGITS.sub("#", norm) if len(norm.split()) <= SHORT_LINE_WORDS else norm


def _edges(lines: list[dict]) -> tuple[list[dict], list[dict]]:
    texts = [ln for ln in lines if (ln.get("text") or "").strip()]
    top = texts[:EDGE_LINES]
    bottom = [ln for ln in texts[-EDGE_LINES:] if all(ln is not t for t in top)]
    return top, bottom


def strip_repeated_lines(pages: list[list[dict]]) -> list[dict]:
    """Remove page headers and footers in place.

    A line is removed only when it is among the first (header) or last (footer) EDGE_LINES
    lines of a page and the same key occurs in that same position on at least REPEAT_MIN_PAGES
    pages and REPEAT_MIN_SHARE of all pages. A page is never emptied: if removal would leave no
    text, that page is kept as it is. Returns what was removed (example text and page count).
    """
    n = len(pages)
    if n < REPEAT_MIN_PAGES:
        return []
    seen: dict[tuple[str, str], set[int]] = {}
    for i, lines in enumerate(pages):
        top, bottom = _edges(lines)
        for where, group in (("top", top), ("bottom", bottom)):
            for ln in group:
                seen.setdefault((where, _edge_key(ln["text"])), set()).add(i)
    threshold = max(REPEAT_MIN_PAGES, int(REPEAT_MIN_SHARE * n + 0.999))
    repeated = {wk for wk, idx in seen.items() if len(idx) >= threshold}
    if not repeated:
        return []
    removed: dict[tuple[str, str], dict] = {}
    for lines in pages:
        top, bottom = _edges(lines)
        drop = {id(ln) for where, group in (("top", top), ("bottom", bottom)) for ln in group
                if (where, _edge_key(ln["text"])) in repeated}
        keep = [ln for ln in lines if id(ln) not in drop]
        if drop and not any((ln.get("text") or "").strip() for ln in keep):
            continue  # header/footer-only page: keep it rather than create an empty page
        for where, group in (("top", top), ("bottom", bottom)):
            for ln in group:
                if id(ln) in drop:
                    r = removed.setdefault((where, _edge_key(ln["text"])),
                                           {"position": "header" if where == "top" else "footer",
                                            "example": ln["text"][:120], "pages": 0})
                    r["pages"] += 1
        lines[:] = keep
    return list(removed.values())


def _line_style(line: dict) -> tuple[float, bool]:
    chars = line.get("chars") or []
    if not chars:
        return 0.0, False
    sizes = [round(float(c.get("size", 0)), 1) for c in chars if str(c.get("text", "")).strip()]
    size = Counter(sizes).most_common(1)[0][0] if sizes else 0.0
    bold = sum(1 for c in chars if "bold" in str(c.get("fontname", "")).lower()) > len(chars) * 0.6
    return size, bold


class PdfParser:
    kind = "pdf"

    def parse(self, path: Path, options: ParseOptions) -> ExtractedDocument:
        import pdfplumber

        try:
            pdf = pdfplumber.open(str(path))
        except Exception as exc:  # noqa: BLE001
            raise ParseError("pdf_unreadable", f"PDF could not be opened: {type(exc).__name__}") from exc

        with pdf:
            if getattr(pdf, "is_encrypted", False):
                raise ParseError("pdf_encrypted", "Encrypted PDFs are not supported")
            n_pages = len(pdf.pages)
            if n_pages > options.max_pdf_pages:
                raise ParseError("too_many_pages", f"PDF has {n_pages} pages (limit {options.max_pdf_pages})")

            # Pass 1: collect lines and font statistics.
            pages: list[list[dict]] = []
            size_hist: Counter[float] = Counter()
            for page in pdf.pages:
                try:
                    lines = page.extract_text_lines(layout=False, strip=True, return_chars=True)
                except Exception:  # noqa: BLE001 - malformed page
                    lines = []
                for ln in lines:
                    size, bold = _line_style(ln)
                    ln["_size"], ln["_bold"] = size, bold
                    size_hist[size] += len(ln.get("text", ""))
                pages.append(lines)

            body_size = size_hist.most_common(1)[0][0] if size_hist else 10.0
            heading_sizes = sorted({s for s in size_hist if s >= body_size * 1.15}, reverse=True)[:4]

            removed = strip_repeated_lines(pages) if options.strip_repeated_lines else []
            meta = pdf.metadata or {}
            b = DocumentBuilder(title=options.title_hint or (meta.get("Title") or None))
            b.metadata.update({"page_count": n_pages, "pdf_producer": str(meta.get("Producer", ""))[:120]})
            ocr_pages: list[int] = []
            scanned_pages: list[int] = []

            unmapped_total = 0
            for pno, (page, lines) in enumerate(zip(pdf.pages, pages), start=1):
                page_unmapped = 0
                for ln in lines:
                    ln["text"], n = clean_cids(ln.get("text") or "")
                    page_unmapped += n
                unmapped_total += page_unmapped
                text_chars = sum(len(ln.get("text", "")) for ln in lines)
                words = sum(len((ln.get("text") or "").split()) for ln in lines) or 1
                garbled = page_unmapped / (words + page_unmapped) > UNMAPPED_RATIO_FOR_OCR
                if garbled and options.ocr_enabled and len(ocr_pages) < options.max_ocr_pages:
                    # Fonts without Unicode maps (common for Khmer PDFs): read the rendered page instead.
                    text = self._ocr(page, options)
                    b.start_page(pno, ocr=True)
                    ocr_pages.append(pno)
                    b.warnings.append(f"page {pno}: text layer had unmapped glyphs; used OCR")
                    for par in re.split(r"\n\s*\n", text):
                        b.add("paragraph", par.replace("\n", " "), page=pno)
                    continue
                if text_chars < MIN_TEXT_CHARS:
                    has_images = bool(getattr(page, "images", []))
                    if has_images or text_chars == 0:
                        scanned_pages.append(pno)
                        if options.ocr_enabled and len(ocr_pages) < options.max_ocr_pages:
                            text = self._ocr(page, options)
                            b.start_page(pno, ocr=True)
                            ocr_pages.append(pno)
                            for par in re.split(r"\n\s*\n", text):
                                b.add("paragraph", par.replace("\n", " "), page=pno)
                            continue
                        b.warnings.append(f"page {pno}: scanned page without OCR")
                b.start_page(pno)
                self._emit_lines(b, lines, pno, body_size, heading_sizes)
            doc = b.build()

        doc.metadata.update({"ocr_pages": ocr_pages, "scanned_pages": scanned_pages, "body_font_size": body_size,
                             "unmapped_glyphs": unmapped_total, "removed_headers_footers": removed})
        if removed:
            doc.warnings.append(f"Removed {sum(r['pages'] for r in removed)} repeated header/footer lines "
                                f"({len(removed)} distinct); set PDF_STRIP_REPEATED_LINES=false to keep them")
        if unmapped_total:
            doc.warnings.append(f"{unmapped_total} glyphs had no Unicode mapping and were removed")
        if scanned_pages and not ocr_pages:
            doc.warnings.append("Scanned pages detected but OCR is disabled or over the page limit")
        if not doc.title:
            first_heading = next((bl.text for bl in doc.blocks if bl.type == "heading"), None)
            doc.title = first_heading
        return doc

    @staticmethod
    def _ocr(page, options: ParseOptions) -> str:  # noqa: ANN001
        import pytesseract

        image = page.to_image(resolution=300).original
        return pytesseract.image_to_string(image, lang=options.ocr_languages, timeout=120)

    @staticmethod
    def _emit_lines(b: DocumentBuilder, lines: list[dict], pno: int, body: float, heading_sizes: list[float]) -> None:
        para: list[str] = []
        list_items: list[str] = []
        last_bottom: float | None = None

        def flush() -> None:
            nonlocal para, list_items
            if list_items:
                b.add("list", "\n".join(list_items), page=pno)
                list_items = []
            if para:
                b.add("paragraph", " ".join(para), page=pno)
                para = []

        for ln in lines:
            text = (ln.get("text") or "").strip()
            if not text:
                continue
            size, bold = ln["_size"], ln["_bold"]
            words = len(text.split())
            is_heading = False
            level = None
            if size in heading_sizes and words <= 16:
                is_heading, level = True, heading_sizes.index(size) + 1
            elif bold and words <= 12 and size >= body * 0.98 and not text.endswith((".", ",", ";")):
                is_heading, level = True, len(heading_sizes) + 1
            gap = (float(ln.get("top", 0)) - last_bottom) if last_bottom is not None else 0
            line_h = max(size, 1.0)
            last_bottom = float(ln.get("bottom", ln.get("top", 0)))
            if is_heading:
                flush()
                b.add("heading", text, level=min(level or 1, 6), page=pno)
                continue
            if BULLET.match(text):
                if para:
                    flush()
                list_items.append(text)
                continue
            if list_items and gap < line_h * 0.9 and not BULLET.match(text):
                list_items[-1] += " " + text  # wrapped bullet line
                continue
            if gap > line_h * 1.2:
                flush()
            para.append(text)
        flush()
