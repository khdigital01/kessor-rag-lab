"""JSON parser with configurable field mapping for structured support tickets.

A JSON file that contains ticket-like records (a list of objects, or an object holding such
a list under tickets/items/records/data) becomes one `ticket` block per record. Customer
personal data fields are not copied into knowledge text unless explicitly mapped.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shared.extracted import DocumentBuilder, ExtractedDocument

from .base import ParseOptions, read_text

TICKET_FIELDS: dict[str, list[str]] = {
    "ticket_id": ["ticket_id", "id", "key", "number", "ticket_number"],
    "title": ["title", "subject", "summary"],
    "product": ["product", "service", "product_name", "category"],
    "problem": ["problem", "issue", "description", "question"],
    "symptoms": ["symptoms", "symptom", "observed_behavior"],
    "error_codes": ["error_codes", "error_code", "errors", "error"],
    "troubleshooting": ["troubleshooting", "troubleshooting_steps", "steps", "diagnosis"],
    "root_cause": ["root_cause", "cause"],
    "resolution": ["resolution", "solution", "fix", "answer"],
    "language": ["language", "lang"],
    "created_at": ["created_at", "created", "date"],
}
FIELD_LABELS = {
    "product": "Product",
    "problem": "Problem",
    "symptoms": "Symptoms",
    "error_codes": "Error codes",
    "troubleshooting": "Troubleshooting",
    "root_cause": "Root cause",
    "resolution": "Resolution",
}
LIST_KEYS = ("tickets", "items", "records", "data", "results", "articles")


def _as_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, list):
        if all(not isinstance(x, (dict, list)) for x in v) and all(len(str(x)) <= 40 for x in v):
            return ", ".join(" ".join(str(x).split()) for x in v)  # codes, tags: keep on one line
        return "\n".join(f"- {_as_text(x)}" if not isinstance(x, dict) else _as_text(x) for x in v)
    if isinstance(v, dict):
        return "; ".join(f"{k}: {_as_text(x)}" for k, x in v.items())
    return " ".join(str(v).split())


def map_ticket(record: dict, field_map: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    lower = {k.lower(): k for k in record}
    for canonical, candidates in TICKET_FIELDS.items():
        source = field_map.get(canonical)
        keys = [source] if source else candidates
        for k in keys:
            if k and k.lower() in lower:
                out[canonical] = _as_text(record[lower[k.lower()]])
                break
    return out


def render_ticket(t: dict[str, str]) -> str:
    lines = [f"Ticket {t.get('ticket_id', '')}: {t.get('title', '')}".strip(": ")]
    for key, label in FIELD_LABELS.items():
        if t.get(key):
            value = t[key]
            lines.append(f"{label}:" + ("\n" + value if "\n" in value else f" {value}"))
    return "\n".join(lines)


def _is_ticket(rec: Any, field_map: dict[str, str] | None = None) -> bool:
    if not isinstance(rec, dict):
        return False
    mapped = map_ticket(rec, field_map or {})
    signal = sum(1 for c in ("title", "problem", "symptoms", "troubleshooting", "root_cause", "resolution") if mapped.get(c))
    return signal >= 2


class JsonParser:
    kind = "json"

    def parse(self, path: Path, options: ParseOptions) -> ExtractedDocument:
        data = json.loads(read_text(path, options.encoding))
        records = data
        if isinstance(data, dict):
            for k in LIST_KEYS:
                if isinstance(data.get(k), list):
                    records = data[k]
                    break
        b = DocumentBuilder(title=options.title_hint)
        if isinstance(records, list) and records and sum(_is_ticket(r, options.json_field_map) for r in records) >= max(1, len(records) // 2):
            ids = []
            for rec in records:
                if not isinstance(rec, dict):
                    continue
                t = map_ticket(rec, options.json_field_map)
                tid = t.get("ticket_id") or f"record-{len(ids) + 1}"
                t["ticket_id"] = tid
                ids.append(tid)
                b.add("ticket", render_ticket(t), data={"ticket_id": tid, "fields": t})
            doc = b.build()
            doc.metadata.update({"record_type": "tickets", "records": len(ids), "source_ids": ids[:5000]})
            return doc
        # Generic JSON: one paragraph per top-level item / key.
        items = records if isinstance(records, list) else [records]
        for item in items:
            if isinstance(item, dict):
                title = item.get("title") or item.get("name")
                if title:
                    b.add("heading", str(title), level=2)
                b.add("paragraph", "\n".join(f"{k}: {_as_text(v)}" for k, v in item.items() if k not in ("title", "name")))
            else:
                b.add("paragraph", _as_text(item))
        doc = b.build()
        doc.metadata.update({"record_type": "generic", "records": len(items)})
        return doc
