"""Upload validation: extension allow-list, magic-byte signatures, archive-bomb limits.

The declared Content-Type from the browser is never trusted; the detected type wins and a
mismatch between extension and content is rejected.
"""
from __future__ import annotations

import csv
import io
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

ALLOWED = {
    ".pdf": ("pdf", "application/pdf"),
    ".docx": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ".xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ".txt": ("txt", "text/plain"),
    ".md": ("markdown", "text/markdown"),
    ".markdown": ("markdown", "text/markdown"),
    ".html": ("html", "text/html"),
    ".htm": ("html", "text/html"),
    ".csv": ("csv", "text/csv"),
    ".json": ("json", "application/json"),
}
TEXT_KINDS = {"txt", "markdown", "html", "csv", "json"}

_EXECUTABLE_MAGIC = (b"MZ", b"\x7fELF", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa", b"\xcf\xfa\xed\xfe", b"#!")


class FileRejected(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class FileTypeInfo:
    kind: str
    mime: str
    extension: str
    encoding: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class ZipLimits:
    max_entries: int = 10_000
    max_uncompressed_bytes: int = 200 * 1024 * 1024
    max_ratio: int = 100


def _check_zip(path: Path, limits: ZipLimits, required: str, kind: str) -> None:
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            if len(infos) > limits.max_entries:
                raise FileRejected("archive_too_many_entries", f"{kind.upper()} has too many internal parts")
            total = 0
            names = set()
            for info in infos:
                name = info.filename
                if name.startswith("/") or ".." in Path(name).parts:
                    raise FileRejected("archive_path_traversal", "Archive contains unsafe paths")
                if info.flag_bits & 0x1:
                    raise FileRejected("archive_encrypted", "Encrypted documents are not supported")
                total += info.file_size
                if info.compress_size > 0 and info.file_size / info.compress_size > limits.max_ratio and info.file_size > 1_000_000:
                    raise FileRejected("archive_bomb", "Document expands to an unsafe size (compression ratio)")
                names.add(name)
            if total > limits.max_uncompressed_bytes:
                raise FileRejected("archive_bomb", "Document expands to an unsafe size")
            if "[Content_Types].xml" not in names or required not in names:
                raise FileRejected("signature_mismatch", f"File is not a valid {kind.upper()} document")
            if any(n.lower().endswith("vbaproject.bin") for n in names):
                raise FileRejected("macro_detected", "Macro-enabled documents are not accepted")
            ct = zf.read("[Content_Types].xml").decode("utf-8", "replace").lower()
            if "macroenabled" in ct or "vbaproject" in ct:
                raise FileRejected("macro_detected", "Macro-enabled documents are not accepted")
    except zipfile.BadZipFile as exc:
        raise FileRejected("signature_mismatch", f"File is not a valid {kind.upper()} document") from exc


def _decode_text(head: bytes) -> str:
    if head.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    if b"\x00" in head:
        raise FileRejected("binary_content", "Text file contains binary data")
    try:
        head.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError as exc:
        # Allow a multibyte character cut at the sample boundary.
        if exc.start >= len(head) - 4:
            return "utf-8"
        raise FileRejected("invalid_encoding", "Text files must be UTF-8 (or UTF-16 with BOM)") from exc


def validate_file(path: str | Path, filename: str, max_bytes: int, zip_limits: ZipLimits | None = None) -> FileTypeInfo:
    path = Path(path)
    zip_limits = zip_limits or ZipLimits()
    ext = Path(filename.lower()).suffix
    if ext not in ALLOWED:
        raise FileRejected("unsupported_type", f"File type '{ext or 'none'}' is not supported")
    kind, mime = ALLOWED[ext]
    size = path.stat().st_size
    if size == 0:
        raise FileRejected("empty_file", "File is empty")
    if size > max_bytes:
        raise FileRejected("file_too_large", f"File exceeds the {max_bytes // (1024 * 1024)} MB limit")

    with path.open("rb") as f:
        head = f.read(65536)
    info = FileTypeInfo(kind=kind, mime=mime, extension=ext)

    if kind == "pdf":
        if not head.lstrip(b"\x00\t\n\r ")[:5] == b"%PDF-":
            raise FileRejected("signature_mismatch", "File is not a valid PDF")
        tail = path.read_bytes()[-2048:] if size < 50_000_000 else b"%%EOF"
        if b"%%EOF" not in tail:
            info.warnings.append("pdf_missing_eof_marker")
        if b"/JavaScript" in head or b"/JS " in head:
            info.warnings.append("pdf_contains_javascript_reference")
        return info

    if kind in ("docx", "xlsx"):
        if not head.startswith(b"PK\x03\x04"):
            raise FileRejected("signature_mismatch", f"File is not a valid {kind.upper()} document")
        required = "word/document.xml" if kind == "docx" else "xl/workbook.xml"
        _check_zip(path, zip_limits, required, kind)
        return info

    # Text-based formats
    if head.startswith(_EXECUTABLE_MAGIC) or head.startswith(b"PK\x03\x04") or head.startswith(b"%PDF-"):
        raise FileRejected("signature_mismatch", "File content does not match its text extension")
    info.encoding = _decode_text(head)
    if kind == "json":
        try:
            json.loads(path.read_text(encoding=info.encoding))
        except (ValueError, UnicodeDecodeError) as exc:
            raise FileRejected("invalid_json", "JSON file could not be parsed") from exc
    elif kind == "html":
        sample = head.decode(info.encoding if info.encoding != "utf-16" else "utf-16", "replace").lower()
        if "<" not in sample or not any(t in sample for t in ("<html", "<body", "<p", "<div", "<h1", "<article", "<!doctype")):
            raise FileRejected("signature_mismatch", "File does not look like HTML")
    elif kind == "csv":
        sample = head.decode(info.encoding if info.encoding != "utf-16" else "utf-16", "replace")
        try:
            csv.Sniffer().sniff(sample[:8192], delimiters=",;\t|")
        except csv.Error:
            if "\n" not in sample:
                raise FileRejected("invalid_csv", "CSV file has no recognizable rows") from None
            info.warnings.append("csv_dialect_guess_failed")
    return info


def neutralize_spreadsheet_formula(value: str) -> str:
    """CSV/XLSX export protection against formula injection."""
    if value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def sniff_upload_bytes(data: bytes) -> io.BytesIO:  # helper for tests
    return io.BytesIO(data)
