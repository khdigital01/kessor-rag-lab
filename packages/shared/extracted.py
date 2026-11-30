"""Structured extraction result shared by parsers (worker) and chunkers (worker and API).

All offsets are character offsets into `ExtractedDocument.text`.
"""
from __future__ import annotations

import bisect
from dataclasses import asdict, dataclass, field
from typing import Any

BLOCK_TYPES = ("heading", "paragraph", "list", "table", "code", "ticket", "page_break")


@dataclass
class Block:
    type: str
    text: str
    start: int = 0
    end: int = 0
    page: int | None = None
    level: int | None = None  # heading level
    heading_path: list[str] = field(default_factory=list)
    sheet: str | None = None
    row_start: int | None = None
    row_end: int | None = None
    # Tables: {"header": [...], "rows": [[...], ...], "row_numbers": [...]}
    # Tickets: {"ticket_id": ..., "fields": {...}}
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Section:
    heading: str | None
    level: int
    heading_path: list[str]
    start: int
    end: int
    page_start: int | None = None
    page_end: int | None = None
    sheet: str | None = None
    section_type: str = "section"


@dataclass
class PageSpan:
    page: int
    start: int
    end: int
    ocr: bool = False


@dataclass
class ExtractedDocument:
    text: str
    blocks: list[Block] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    pages: list[PageSpan] = field(default_factory=list)
    title: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    # -------------------------------------------------------------- serialization
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ExtractedDocument:
        return cls(
            text=d["text"],
            blocks=[Block(**b) for b in d.get("blocks", [])],
            sections=[Section(**s) for s in d.get("sections", [])],
            pages=[PageSpan(**p) for p in d.get("pages", [])],
            title=d.get("title"),
            metadata=d.get("metadata", {}),
            warnings=d.get("warnings", []),
        )

    # -------------------------------------------------------------- lookups
    def page_at(self, offset: int) -> int | None:
        if not self.pages:
            return None
        starts = [p.start for p in self.pages]
        i = bisect.bisect_right(starts, offset) - 1
        return self.pages[max(i, 0)].page

    def section_at(self, offset: int) -> Section | None:
        best: Section | None = None
        for s in self.sections:
            if s.start <= offset < max(s.end, s.start + 1):
                if best is None or s.level >= best.level:
                    best = s
        return best


class DocumentBuilder:
    """Accumulates blocks into a normalized text with consistent offsets and sections."""

    def __init__(self, title: str | None = None):
        self.parts: list[str] = []
        self.length = 0
        self.blocks: list[Block] = []
        self.pages: list[PageSpan] = []
        self.heading_stack: list[tuple[int, str]] = []
        self.title = title
        self.warnings: list[str] = []
        self.metadata: dict[str, Any] = {}
        self._current_page: int | None = None
        self._page_start = 0
        self._page_ocr = False

    def current_path(self) -> list[str]:
        return [h for _, h in self.heading_stack]

    def start_page(self, page: int, ocr: bool = False) -> None:
        self.end_page()
        self._current_page = page
        self._page_start = self.length
        self._page_ocr = ocr

    def end_page(self) -> None:
        if self._current_page is not None:
            self.pages.append(PageSpan(page=self._current_page, start=self._page_start, end=self.length, ocr=self._page_ocr))
            self._current_page = None

    def add(self, block_type: str, text: str, **kw: Any) -> Block | None:
        from .text import normalize_text

        text = normalize_text(text)
        if not text:
            return None
        if block_type == "heading":
            level = int(kw.get("level") or 1)
            while self.heading_stack and self.heading_stack[-1][0] >= level:
                self.heading_stack.pop()
            self.heading_stack.append((level, text))
        sep = "\n\n" if self.parts else ""
        start = self.length + len(sep)
        self.parts.append(sep + text)
        self.length = start + len(text)
        block = Block(
            type=block_type,
            text=text,
            start=start,
            end=self.length,
            page=kw.get("page", self._current_page),
            level=kw.get("level"),
            heading_path=self.current_path(),
            sheet=kw.get("sheet"),
            row_start=kw.get("row_start"),
            row_end=kw.get("row_end"),
            data=kw.get("data") or {},
        )
        self.blocks.append(block)
        return block

    def build(self) -> ExtractedDocument:
        self.end_page()
        text = "".join(self.parts)
        sections = build_sections(self.blocks, len(text))
        for s in sections:
            pages = [b.page for b in self.blocks if b.page is not None and s.start <= b.start < s.end]
            if pages:
                s.page_start, s.page_end = min(pages), max(pages)
        return ExtractedDocument(
            text=text,
            blocks=self.blocks,
            sections=sections,
            pages=self.pages,
            title=self.title,
            metadata=self.metadata,
            warnings=self.warnings,
        )


def build_sections(blocks: list[Block], text_len: int) -> list[Section]:
    """Sections start at each heading and end where the next heading of the same or higher
    level starts. Content before the first heading becomes an untitled preamble section."""
    sections: list[Section] = []
    headings = [b for b in blocks if b.type == "heading"]
    first_start = headings[0].start if headings else text_len
    if blocks and first_start > 0:
        sections.append(Section(heading=None, level=0, heading_path=[], start=0, end=first_start, section_type="preamble"))
    for i, h in enumerate(headings):
        level = h.level or 1
        end = text_len
        for nxt in headings[i + 1 :]:
            if (nxt.level or 1) <= level:
                end = nxt.start
                break
        sheet = h.sheet
        sections.append(
            Section(
                heading=h.text,
                level=level,
                heading_path=list(h.heading_path),
                start=h.start,
                end=end,
                sheet=sheet,
                section_type="sheet" if sheet and level == 1 else "section",
            )
        )
    return sections
