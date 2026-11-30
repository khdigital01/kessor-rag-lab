"""Word (DOCX) parser preserving headings, paragraphs, lists and tables in document order."""
from __future__ import annotations

import re
from pathlib import Path

from shared.extracted import DocumentBuilder, ExtractedDocument

from .base import ParseError, ParseOptions
from .text_parser import render_table

HEADING_STYLE = re.compile(r"^(?:heading|überschrift|titre)\s*(\d)", re.IGNORECASE)


class DocxParser:
    kind = "docx"

    def parse(self, path: Path, options: ParseOptions) -> ExtractedDocument:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        try:
            document = docx.Document(str(path))
        except Exception as exc:  # noqa: BLE001
            raise ParseError("docx_unreadable", f"DOCX could not be opened: {type(exc).__name__}") from exc

        core_title = (document.core_properties.title or "").strip() or None
        b = DocumentBuilder(title=options.title_hint or core_title)
        list_buf: list[str] = []
        title = core_title

        def flush_list() -> None:
            nonlocal list_buf
            if list_buf:
                b.add("list", "\n".join(list_buf))
                list_buf = []

        body = document.element.body
        for child in body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                p = Paragraph(child, document)
                text = p.text.strip()
                if not text:
                    continue
                style = (p.style.name if p.style is not None else "") or ""
                m = HEADING_STYLE.match(style)
                if style.lower() == "title":
                    flush_list()
                    b.add("heading", text, level=1)
                    title = title or text
                    continue
                if m:
                    flush_list()
                    b.add("heading", text, level=int(m.group(1)))
                    continue
                is_list = "list" in style.lower() or child.find(
                    ".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}numPr"
                ) is not None
                if is_list:
                    list_buf.append(f"- {text}")
                    continue
                flush_list()
                b.add("paragraph", text)
            elif tag == "tbl":
                flush_list()
                table = Table(child, document)
                rows = []
                for r in table.rows:
                    cells = []
                    prev = None
                    for c in r.cells:  # merged cells repeat the same object
                        if prev is not None and c._tc is prev:
                            continue
                        prev = c._tc
                        cells.append(" ".join(c.text.split()))
                    rows.append(cells)
                if not rows:
                    continue
                header, data_rows = rows[0], rows[1:]
                b.add(
                    "table",
                    render_table(header, data_rows),
                    data={"header": header, "rows": data_rows, "row_numbers": list(range(2, len(data_rows) + 2))},
                )
        flush_list()
        doc = b.build()
        doc.title = options.title_hint or title or next((x.text for x in doc.blocks if x.type == "heading"), None)
        doc.metadata["author_present"] = bool(document.core_properties.author)
        return doc
