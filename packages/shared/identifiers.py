"""Exact technical identifiers for keyword retrieval.

Full-text search stems and splits words, so it cannot promise exact matches for values such as
`CVE-2021-44228`, `10.0.0.1` (which must not match `10.0.0.10`), a SHA-256 digest, `8.0.36` or
`log4j-core@2.14.1`. This module extracts those values with conservative patterns. They are
stored, lower-cased, in `chunk_revisions.identifiers` (a GIN-indexed text array), and keyword
search matches them by equality.

Kinds: cve, ghsa, cwe, purl, package, md5, sha1, sha256, sha512, ipv4 (incl. CIDR), ipv6,
domain, version, error_code, code (upper-case codes such as ERR-VPC-1042, ORA-00942,
MAX_CONNECTIONS), port.

The patterns are heuristics. A value can be missed (for example a version written as "8.0"
without a "v" or "version" prefix) or, rarely, extracted from ordinary text. Both cases only
affect ranking, never access control.
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass

MAX_VALUES_PER_TEXT = 200

# File extensions that look like top-level domains ("config.json") and are not hosts.
_FILE_EXT = frozenset({
    "json", "md", "txt", "pdf", "py", "js", "ts", "tsx", "yaml", "yml", "conf", "cfg", "ini", "log", "csv", "html",
    "htm", "xml", "sh", "exe", "dll", "so", "zip", "gz", "tgz", "tar", "sql", "docx", "xlsx", "pptx", "png", "jpg",
    "jpeg", "gif", "svg", "jar", "war", "deb", "rpm", "msi", "toml", "lock", "env", "pem", "crt", "key", "service",
    "socket", "d", "bak", "tmp", "old", "cnf", "sock", "pid", "img", "iso", "bin", "whl", "rb", "go", "rs", "java",
    "php", "c", "h", "cpp", "properties",
})

# Order matters: specific kinds first; a character span claimed by one kind is skipped by later kinds.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("purl", re.compile(r"\bpkg:[a-z][a-z0-9.+-]*/[A-Za-z0-9._~%/-]+(?:@[A-Za-z0-9._+~-]+)?", re.I)),
    ("cve", re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.I)),
    ("ghsa", re.compile(r"\bGHSA(?:-[23456789cfghjmpqrvwx]{4}){3}\b", re.I)),
    ("cwe", re.compile(r"\bCWE-\d{1,5}\b", re.I)),
    ("sha512", re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{128}(?![0-9A-Fa-f])")),
    ("sha256", re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{64}(?![0-9A-Fa-f])")),
    ("sha1", re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{40}(?![0-9A-Fa-f])")),
    ("md5", re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{32}(?![0-9A-Fa-f])")),
    ("ipv4", re.compile(
        r"(?<![\w.])(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:/\d{1,2})?(?![\w.]*\d)")),
    ("ipv6", re.compile(r"(?<![\w:.])[0-9A-Fa-f]{0,4}:[0-9A-Fa-f]{0,4}:[0-9A-Fa-f:.]*(?:/\d{1,3})?(?![\w:])")),
    ("package", re.compile(
        r"(?<![\w@/.-])(?:@[a-z0-9][\w.-]*/)?[A-Za-z][\w.-]*(?:@|==)v?\d+(?:\.\d+){0,3}[A-Za-z0-9]*(?:[-+.][0-9A-Za-z.]+)?")),
    ("error_code", re.compile(
        r"\b(?:ERROR|Error|error|errno)\s+\(?\d{3,5}\)?"
        r"|\bSQLSTATE\s+\(?[0-9A-Z]{5}\)?"
        r"|\bE(?:CONN|ADDR|ACCES|PERM|NOENT|TIMEDOUT|HOST|NET|PIPE|AGAIN|EXIST|INVAL|MFILE|NOSPC|ROFS|BUSY|NOTFOUND)[A-Z]*\b"
        r"|\bE\d{3,}\b|\bERR_[A-Z0-9_]+\b|\b0x[0-9A-Fa-f]{2,16}\b")),
    ("code", re.compile(r"\b[A-Z][A-Z0-9]*(?:[-_][A-Z0-9]+)+\b|\b[A-Z]{2,}\d{2,}\b")),
    ("version", re.compile(
        r"(?<![\w.])v?\d+\.\d+\.\d+(?:\.\d+)?(?:-[0-9A-Za-z.]+)?(?![\w.]*\d)|\b(?:version|ver\.?|v)\s?\d+\.\d+\b", re.I)),
    ("domain", re.compile(r"(?<![\w@.-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}(?![\w-])", re.I)),
    ("port", re.compile(r"\b(?:port|tcp|udp)[\s/]+(\d{2,5})\b", re.I)),
)


@dataclass(frozen=True)
class Identifier:
    kind: str
    value: str  # normalized display form

    @property
    def key(self) -> str:
        """Lower-cased value used for exact matching."""
        return self.value.lower()


def _normalize(kind: str, raw: str) -> str | None:
    v = raw.strip().rstrip(".,;:)")
    if kind in ("cve", "ghsa", "cwe"):
        return v.upper()
    if kind in ("md5", "sha1", "sha256", "sha512"):
        if not re.search(r"[a-fA-F]", v) or not re.search(r"\d", v):
            return None  # only letters or only digits: not a digest
        return v.lower()
    if kind in ("ipv4", "ipv6"):
        try:
            net = ipaddress.ip_network(v, strict=False) if "/" in v else ipaddress.ip_address(v)
        except ValueError:
            return None
        if kind == "ipv6":
            return v.lower() if "/" in v else str(net).lower()
        return v
    if kind == "domain":
        v = v.lower()
        return None if v.rsplit(".", 1)[-1] in _FILE_EXT else v
    if kind == "error_code":
        return re.sub(r"[\s()]+", " ", v).strip().upper()
    if kind == "version":
        return re.sub(r"^(?:version|ver\.?)\s?", "", v, flags=re.I).lower().lstrip("v")
    if kind == "package":
        return v.lower().replace("==", "@")
    if kind == "port":
        return f"port {int(v)}"
    if kind == "code":
        return v.upper()
    if kind == "purl":
        return v.lower()
    return v


def extract_identifiers(text: str) -> list[Identifier]:
    """Identifiers in order of first appearance per kind; each value once."""
    if not text:
        return []
    claimed: list[tuple[int, int]] = []
    out: list[Identifier] = []
    seen: set[str] = set()
    for kind, pattern in _PATTERNS:
        for m in pattern.finditer(text):
            span = m.span()
            if any(s < span[1] and span[0] < e for s, e in claimed):
                continue
            value = _normalize(kind, m.group(1) if kind == "port" else m.group(0))
            if not value:
                continue
            claimed.append(span)
            if value.lower() not in seen:
                seen.add(value.lower())
                out.append(Identifier(kind, value))
    return out


def _derived(ident: Identifier) -> list[str]:
    """Extra lookup values so a document matches narrower questions (stored side only)."""
    v = ident.key
    if ident.kind == "purl" and "@" in v:
        path, version = v.rsplit("@", 1)
        name = path.rsplit("/", 1)[-1]
        return [f"{name}@{version}", version, name]
    if ident.kind == "package" and "@" in v[1:]:
        name, version = v[1:].rsplit("@", 1) if v.startswith("@") else v.rsplit("@", 1)
        name = ("@" + name) if v.startswith("@") else name
        return [version.lstrip("v"), name]
    if ident.kind in ("ipv4", "ipv6") and "/" in v:
        return [v.split("/", 1)[0]]
    return []


def index_values(text: str) -> list[str]:
    """Values stored for a chunk: every identifier plus derived parts (package name, version, CIDR address)."""
    values: list[str] = []
    seen: set[str] = set()
    for ident in extract_identifiers(text):
        for v in [ident.key, *_derived(ident)]:
            if v and v not in seen:
                seen.add(v)
                values.append(v)
    return values[:MAX_VALUES_PER_TEXT]


def query_identifiers(query: str) -> list[Identifier]:
    """Identifiers in a search query (no derived values, so a query never matches more broadly than it says)."""
    return extract_identifiers(query)[:20]
