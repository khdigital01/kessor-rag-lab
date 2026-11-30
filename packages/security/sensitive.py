"""Detection of potentially sensitive content (credentials, keys, personal data).

Only finding *types* and *counts* (plus character offsets for the reviewer UI) are stored;
matched values are never logged or persisted outside the document itself.
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass

PATTERNS: dict[str, re.Pattern[str]] = {
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    "aws_access_key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "password_assignment": re.compile(
        r"(?i)\b(?:password|passwd|pwd|secret|passphrase)\s*[:=]\s*(?!\*{3,}|<|\[|\{\{|x{3,}|redacted)[^\s,;]{4,}"
    ),
    "api_token": re.compile(r"(?i)\b(?:api[_-]?key|token|bearer)\s*[:=]?\s*[A-Za-z0-9_\-\.]{24,}\b"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "phone_kh": re.compile(r"(?:\+855|\b0)(?:[\s-]?\d){8,9}\b"),
}
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")


def _luhn(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()]
    if len(digits) < 13:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


@dataclass
class Finding:
    kind: str
    start: int
    end: int


def scan(text: str, max_findings: int = 500) -> list[Finding]:
    findings: list[Finding] = []
    for kind, pattern in PATTERNS.items():
        for m in pattern.finditer(text):
            findings.append(Finding(kind, m.start(), m.end()))
    for m in IPV4.finditer(text):
        try:
            ip = ipaddress.ip_address(m.group())
        except ValueError:
            continue
        if ip.is_global:
            findings.append(Finding("public_ip", m.start(), m.end()))
    for m in CARD.finditer(text):
        if _luhn(m.group()):
            findings.append(Finding("payment_card", m.start(), m.end()))
    findings.sort(key=lambda f: f.start)
    return findings[:max_findings]


HIGH_RISK = {"private_key", "aws_access_key", "password_assignment", "api_token", "jwt", "payment_card"}


def summarize(findings: list[Finding]) -> dict:
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.kind] = counts.get(f.kind, 0) + 1
    return {
        "counts": counts,
        "high_risk": sorted(k for k in counts if k in HIGH_RISK),
        "total": sum(counts.values()),
    }


def findings_in_span(findings: list[Finding], start: int, end: int) -> dict:
    return summarize([f for f in findings if f.start < end and f.end > start])
