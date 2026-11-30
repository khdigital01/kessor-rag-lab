"""Text normalization, Khmer handling, language detection and keyword helpers.

Khmer notes
-----------
* Khmer (U+1780-U+17FF, U+19E0-U+19FF) uses combining vowel signs and the COENG sign
  (U+17D2) to build subscript consonants. We only apply NFC normalization, which is safe for
  Khmer; NFKC is avoided because compatibility folding can alter characters.
* Khmer is written without spaces between words. U+200B ZERO WIDTH SPACE is often used as an
  invisible word separator and is preserved. Zero-width joiners/non-joiners are preserved.
* PostgreSQL full-text parsing does not segment Khmer words. For keyword search we index
  hashed bigrams of Khmer grapheme clusters (ASCII tokens such as `km1a2b3c4d`), so matching
  does not depend on the database locale. The same transformation is applied to queries.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata

import regex

KHMER_RE = re.compile(r"[ក-៿᧠-᧿]")
KHMER_RUN_RE = regex.compile(r"[\p{Khmer}​‌‍]+")
LATIN_RE = re.compile(r"[A-Za-z]")
KHMER_SENTENCE_END = ("។", "៕")  # ។ ៕

# Invisible / control characters that carry no meaning. ZWSP/ZWNJ/ZWJ are kept on purpose.
_STRIP_CHARS = {
    "­",  # soft hyphen
    "﻿",  # byte order mark / ZWNBSP
    "⁠",  # word joiner
    "᠎",
}
_CONTROL_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")
_SPACE_RE = re.compile(r"[ \t  -   　]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")

IPV4_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:/\d{1,2})?\b")
TECH_TOKEN_RE = re.compile(
    r"\b(?:[A-Z][A-Z0-9]*(?:[_-][A-Z0-9]+)+|[A-Z]{2,}-?\d{2,}|0x[0-9A-Fa-f]{2,}|E\d{3,}|ERR_[A-Z_]+)\b"
)
PORT_RE = re.compile(r"\bport\s+(\d{2,5})\b", re.IGNORECASE)


def normalize_text(text: str) -> str:
    """Unicode NFC, strip control characters, normalize whitespace, keep paragraph breaks."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = unicodedata.normalize("NFC", text)
    text = "".join(ch for ch in text if ch not in _STRIP_CHARS)
    text = _CONTROL_RE.sub("", text)
    lines = [_SPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = _MULTI_NEWLINE_RE.sub("\n\n", text)
    return text.strip()


def khmer_ratio(text: str) -> float:
    letters = sum(1 for ch in text if ch.isalpha() or KHMER_RE.match(ch))
    if not letters:
        return 0.0
    return len(KHMER_RE.findall(text)) / letters


def detect_language(text: str) -> str:
    """Script-based detection: 'km', 'en', 'mixed' or 'unknown'.

    This is intentionally simple and deterministic. It distinguishes Khmer from Latin-script
    text, which is what retrieval filtering needs in Phase 1.
    """
    sample = text[:200_000]
    km = len(KHMER_RE.findall(sample))
    latin = len(LATIN_RE.findall(sample))
    total = km + latin
    if total < 10:
        return "unknown"
    km_share = km / total
    if km_share >= 0.8:
        return "km"
    if km_share <= 0.05:
        return "en"
    return "mixed"


def content_checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalized_for_duplicates(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip().casefold()


def khmer_clusters(text: str) -> list[str]:
    """Extended grapheme clusters of the Khmer runs in `text` (separators removed)."""
    clusters: list[str] = []
    for run in KHMER_RUN_RE.findall(text):
        run = run.replace("​", " ")
        for part in run.split():
            clusters.extend(c for c in regex.findall(r"\X", part) if c.strip("‌‍"))
    return clusters


def _hash_token(s: str) -> str:
    return "km" + hashlib.blake2s(s.encode("utf-8"), digest_size=5).hexdigest()


def khmer_keyword_tokens(text: str) -> list[str]:
    """Hashed Khmer cluster bigrams (unigram fallback for single-cluster words)."""
    tokens: list[str] = []
    for run in KHMER_RUN_RE.findall(text):
        for word in run.replace("​", " ").split():
            cl = [c for c in regex.findall(r"\X", word) if c.strip("‌‍")]
            if len(cl) == 1:
                tokens.append(_hash_token(cl[0]))
            for a, b in zip(cl, cl[1:]):
                tokens.append(_hash_token(a + b))
    return tokens


def technical_tokens(text: str) -> list[str]:
    """Exact technical identifiers: IPv4/CIDR, error codes, constant-style names, ports."""
    found: list[str] = []
    found.extend(IPV4_RE.findall(text))
    found.extend(TECH_TOKEN_RE.findall(text))
    found.extend(f"port{p}" for p in PORT_RE.findall(text))
    seen: set[str] = set()
    out = []
    for tok in found:
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out


def _tech_index_token(tok: str) -> str:
    return "tx" + hashlib.blake2s(tok.lower().encode("utf-8"), digest_size=5).hexdigest()


def keyword_aux(text: str) -> str:
    """Auxiliary keyword field stored next to chunk content (see chunk_revisions.keyword_aux)."""
    parts = khmer_keyword_tokens(text) + [_tech_index_token(t) for t in technical_tokens(text)]
    return " ".join(parts)


def query_keyword_aux(query: str) -> str:
    return keyword_aux(query)


def split_sentences(text: str) -> list[str]:
    """Sentence split for English and Khmer (។ ៕), keeping punctuation with the sentence."""
    parts = regex.split(r"(?<=[.!?។៕])\s+|(?<=[។៕])|\n{2,}", text)
    return [p.strip() for p in parts if p and p.strip()]
