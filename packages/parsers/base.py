"""Parser interface, registry and LangChain loader adapter."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document as LCDocument

from shared.extracted import ExtractedDocument


@dataclass
class ParseOptions:
    title_hint: str | None = None
    encoding: str | None = None
    ocr_enabled: bool = True
    ocr_languages: str = "eng+khm"
    max_pdf_pages: int = 1000
    max_ocr_pages: int = 50
    strip_repeated_lines: bool = True  # PDF: drop page headers/footers repeated on most pages
    max_spreadsheet_cells: int = 500_000
    rows_per_table_block: int = 200
    json_field_map: dict[str, str] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)


class ParseError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class Parser(Protocol):
    kind: str

    def parse(self, path: Path, options: ParseOptions) -> ExtractedDocument: ...


def get_parser(kind: str) -> Parser:
    from . import csv_parser, docx_parser, html_parser, json_parser, pdf_parser, text_parser, xlsx_parser

    registry: dict[str, Parser] = {
        "pdf": pdf_parser.PdfParser(),
        "docx": docx_parser.DocxParser(),
        "xlsx": xlsx_parser.XlsxParser(),
        "csv": csv_parser.CsvParser(),
        "html": html_parser.HtmlParser(),
        "json": json_parser.JsonParser(),
        "markdown": text_parser.MarkdownParser(),
        "txt": text_parser.PlainTextParser(),
    }
    if kind not in registry:
        raise ParseError("unsupported_type", f"No parser for '{kind}'")
    return registry[kind]


def parse_file(path: str | Path, kind: str, options: ParseOptions | None = None) -> ExtractedDocument:
    return get_parser(kind).parse(Path(path), options or ParseOptions())


def read_text(path: Path, encoding: str | None) -> str:
    raw = path.read_bytes()
    for enc in [encoding, "utf-8-sig", "utf-16"] if encoding else ["utf-8-sig", "utf-16"]:
        if not enc:
            continue
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


class ExtractedDocumentLoader(BaseLoader):
    """LangChain loader yielding one Document per extracted block, with source metadata.

    Used by evaluation tooling and future Phase 2 pipelines; the worker uses the structured
    ExtractedDocument directly.
    """

    def __init__(self, path: str | Path, kind: str, options: ParseOptions | None = None, source_id: str | None = None):
        self.path, self.kind, self.options, self.source_id = Path(path), kind, options, source_id

    def lazy_load(self) -> Iterator[LCDocument]:
        doc = parse_file(self.path, self.kind, self.options)
        for i, b in enumerate(doc.blocks):
            yield LCDocument(
                page_content=b.text,
                metadata={
                    "source": self.source_id or self.path.name,
                    "block_index": i,
                    "block_type": b.type,
                    "page": b.page,
                    "heading_path": b.heading_path,
                    "sheet": b.sheet,
                    "start_index": b.start,
                },
            )
