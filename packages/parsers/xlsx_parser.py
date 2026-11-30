"""Excel (XLSX) parser. Formulas are never evaluated: cached values are read with
data_only=True and formula cells without a cached value are counted and reported."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from shared.extracted import DocumentBuilder, ExtractedDocument

from .base import ParseError, ParseOptions
from .text_parser import render_table


def _cell(v) -> str:  # noqa: ANN001
    if v is None:
        return ""
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return " ".join(str(v).split())


def add_table_rows(b: DocumentBuilder, sheet: str, header: list[str], rows: list[tuple[int, list[str]]], per_block: int) -> None:
    for i in range(0, len(rows), per_block):
        group = rows[i : i + per_block]
        b.add(
            "table",
            render_table(header, [r for _, r in group]),
            sheet=sheet,
            row_start=group[0][0],
            row_end=group[-1][0],
            data={"header": header, "rows": [r for _, r in group], "row_numbers": [n for n, _ in group], "sheet": sheet},
        )


class XlsxParser:
    kind = "xlsx"

    def parse(self, path: Path, options: ParseOptions) -> ExtractedDocument:
        import openpyxl

        try:
            wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001
            raise ParseError("xlsx_unreadable", f"XLSX could not be opened: {type(exc).__name__}") from exc

        b = DocumentBuilder(title=options.title_hint)
        cells_seen = 0
        sheet_names: list[str] = []
        try:
            for ws in wb.worksheets:
                sheet_names.append(ws.title)
                rows: list[tuple[int, list[str]]] = []
                header: list[str] | None = None
                header_row = None
                for rno, row in enumerate(ws.iter_rows(values_only=True), start=1):
                    cells_seen += len(row)
                    if cells_seen > options.max_spreadsheet_cells:
                        raise ParseError("too_many_cells", f"Spreadsheet exceeds {options.max_spreadsheet_cells} cells")
                    values = [_cell(v) for v in row]
                    while values and not values[-1]:
                        values.pop()
                    if not any(values):
                        continue
                    if header is None:
                        header, header_row = values, rno
                        continue
                    rows.append((rno, values))
                b.add("heading", f"Sheet: {ws.title}", level=1, sheet=ws.title)
                if header is None:
                    continue
                if not rows:
                    b.add("paragraph", " | ".join(header), sheet=ws.title)
                    continue
                width = max(len(header), max(len(r) for _, r in rows))
                header = header + [f"Column {i + 1}" for i in range(len(header), width)]
                add_table_rows(b, ws.title, header, rows, options.rows_per_table_block)
                b.metadata.setdefault("header_rows", {})[ws.title] = header_row
        finally:
            wb.close()

        # Count formula cells without evaluating them.
        formula_cells = 0
        try:
            wbf = openpyxl.load_workbook(str(path), read_only=True, data_only=False)
            for ws in wbf.worksheets:
                for row in ws.iter_rows(values_only=True):
                    formula_cells += sum(1 for v in row if isinstance(v, str) and v.startswith("="))
            wbf.close()
        except Exception:  # noqa: BLE001
            pass
        doc = b.build()
        doc.metadata.update({"sheet_names": sheet_names, "formula_cells": formula_cells, "cells": cells_seen})
        if formula_cells:
            doc.warnings.append(f"{formula_cells} formula cells were read as cached values and never evaluated")
        doc.title = options.title_hint or (sheet_names[0] if sheet_names else None)
        return doc
