"""Markdown and plain-text parsers."""
from __future__ import annotations

import re
from pathlib import Path

from shared.extracted import DocumentBuilder, ExtractedDocument

from .base import ParseOptions, read_text

ATX = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
SETEXT_1 = re.compile(r"^=+\s*$")
SETEXT_2 = re.compile(r"^-+\s*$")
FENCE = re.compile(r"^(```|~~~)")
LIST_ITEM = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+(\S.{0,100})$")


def _split_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


class MarkdownParser:
    kind = "markdown"

    def parse(self, path: Path, options: ParseOptions) -> ExtractedDocument:
        return parse_markdown(read_text(path, options.encoding), options.title_hint)


def parse_markdown(text: str, title_hint: str | None = None) -> ExtractedDocument:
    b = DocumentBuilder(title=title_hint)
    lines = text.replace("\r\n", "\n").split("\n")
    i, para, title = 0, [], None

    def flush_para() -> None:
        nonlocal para
        if para:
            b.add("paragraph", " ".join(s.strip() for s in para))
            para = []

    while i < len(lines):
        line = lines[i]
        if FENCE.match(line):
            flush_para()
            fence = line[:3]
            code = []
            i += 1
            while i < len(lines) and not lines[i].startswith(fence):
                code.append(lines[i])
                i += 1
            b.add("code", "\n".join(code))
            i += 1
            continue
        m = ATX.match(line)
        if m:
            flush_para()
            level = len(m.group(1))
            b.add("heading", m.group(2), level=level)
            title = title or (m.group(2) if level == 1 else None)
            i += 1
            continue
        if line.strip() and i + 1 < len(lines) and (SETEXT_1.match(lines[i + 1]) or SETEXT_2.match(lines[i + 1])) \
                and not para and not LIST_ITEM.match(line):
            level = 1 if SETEXT_1.match(lines[i + 1]) else 2
            b.add("heading", line.strip(), level=level)
            title = title or (line.strip() if level == 1 else None)
            i += 2
            continue
        if TABLE_ROW.match(line) and i + 1 < len(lines) and TABLE_SEP.match(lines[i + 1]):
            flush_para()
            header = _split_row(line)
            rows, j = [], i + 2
            while j < len(lines) and TABLE_ROW.match(lines[j]):
                rows.append(_split_row(lines[j]))
                j += 1
            rendered = render_table(header, rows)
            b.add("table", rendered, data={"header": header, "rows": rows, "row_numbers": list(range(1, len(rows) + 1))})
            i = j
            continue
        if LIST_ITEM.match(line):
            flush_para()
            items = []
            while i < len(lines) and (LIST_ITEM.match(lines[i]) or (lines[i].startswith("  ") and lines[i].strip() and items)):
                if LIST_ITEM.match(lines[i]):
                    items.append(lines[i].strip())
                else:
                    items[-1] += " " + lines[i].strip()
                i += 1
            b.add("list", "\n".join(items))
            continue
        if not line.strip():
            flush_para()
            i += 1
            continue
        para.append(line)
        i += 1
    flush_para()
    doc = b.build()
    doc.title = title_hint or title
    return doc


def render_table(header: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    for r in rows:
        cells = list(r) + [""] * (len(header) - len(r))
        out.append("| " + " | ".join(str(c) for c in cells[: max(len(header), len(r))]) + " |")
    return "\n".join(out)


class PlainTextParser:
    kind = "txt"

    def parse(self, path: Path, options: ParseOptions) -> ExtractedDocument:
        return parse_plain_text(read_text(path, options.encoding), options.title_hint)


def _looks_like_heading(par: str) -> int | None:
    if "\n" in par or len(par) > 100 or par.endswith((".", ",", ";", ":", "?", "!", "។")):
        return None
    words = par.split()
    if not 1 <= len(words) <= 12:
        return None
    m = NUMBERED_HEADING.match(par)
    if m:
        return min(m.group(1).count(".") + 1, 6)
    letters = [c for c in par if c.isalpha() and c.isascii()]
    if letters and all(c.isupper() for c in letters) and len(letters) >= 4:
        return 1
    return None


def parse_plain_text(text: str, title_hint: str | None = None) -> ExtractedDocument:
    b = DocumentBuilder(title=title_hint)
    paragraphs = re.split(r"\n\s*\n", text.replace("\r\n", "\n"))
    first_heading = None
    for par in paragraphs:
        par = par.strip()
        if not par:
            continue
        level = _looks_like_heading(par)
        if level:
            b.add("heading", par, level=level)
            first_heading = first_heading or par
        elif all(LIST_ITEM.match(line) for line in par.split("\n") if line.strip()):
            b.add("list", par)
        else:
            b.add("paragraph", par)
    doc = b.build()
    doc.title = title_hint or first_heading
    return doc
