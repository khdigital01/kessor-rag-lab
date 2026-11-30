"""CSV parser producing table blocks with header and source row numbers."""
from __future__ import annotations

import csv
import io
from pathlib import Path

from shared.extracted import DocumentBuilder, ExtractedDocument

from .base import ParseError, ParseOptions, read_text
from .xlsx_parser import add_table_rows


class CsvParser:
    kind = "csv"

    def parse(self, path: Path, options: ParseOptions) -> ExtractedDocument:
        text = read_text(path, options.encoding)
        try:
            dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        reader = csv.reader(io.StringIO(text), dialect)
        sheet = Path(options.title_hint or path.name).stem
        b = DocumentBuilder(title=options.title_hint or sheet)
        header: list[str] | None = None
        rows: list[tuple[int, list[str]]] = []
        cells = 0
        for rno, row in enumerate(reader, start=1):
            cells += len(row)
            if cells > options.max_spreadsheet_cells:
                raise ParseError("too_many_cells", "CSV exceeds the cell limit")
            values = [" ".join(c.split()) for c in row]
            if not any(values):
                continue
            if header is None:
                header = values
                continue
            rows.append((rno, values))
        if header is None:
            raise ParseError("empty_csv", "CSV has no rows")
        b.add("heading", f"Table: {sheet}", level=1, sheet=sheet)
        width = max([len(header)] + [len(r) for _, r in rows])
        header = header + [f"Column {i + 1}" for i in range(len(header), width)]
        add_table_rows(b, sheet, header, rows, options.rows_per_table_block)
        doc = b.build()
        doc.metadata.update({"rows": len(rows), "columns": len(header)})
        return doc
