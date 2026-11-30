"""Unicode normalization, Khmer handling, language detection and keyword helpers."""
from __future__ import annotations

import unicodedata

from shared.text import (
    detect_language,
    keyword_aux,
    khmer_clusters,
    khmer_keyword_tokens,
    normalize_text,
    split_sentences,
    technical_tokens,
)

KHMER = "មិនអាចភ្ជាប់ទៅ VPS តាមរយៈ SSH បាន។ ពិនិត្យច្រក 22 ។"


def test_normalize_preserves_khmer_combining_marks():
    out = normalize_text(KHMER)
    assert out == unicodedata.normalize("NFC", KHMER)
    # COENG (U+17D2) subscript sequences and vowel signs survive normalization.
    assert "្" in out  # ភ្ជាប់ contains a coeng
    assert "ភ្ជាប់" in out


def test_normalize_removes_controls_but_keeps_zero_width_separators():
    raw = "Hello\x00\x07 world­﻿\r\n\r\n\r\n\r\nក​ខ"
    out = normalize_text(raw)
    assert "\x00" not in out and "\x07" not in out and "­" not in out and "﻿" not in out
    assert "​" in out  # Khmer word separator kept
    assert "\n\n\n" not in out


def test_normalize_composes_decomposed_latin():
    assert normalize_text("Café") == "Café"


def test_language_detection():
    assert detect_language("Customer cannot connect to the VPS through SSH") == "en"
    assert detect_language("មិនអាចភ្ជាប់ទៅម៉ាស៊ីនមេបានទេ ពិនិត្យច្រកនិងជញ្ជាំងភ្លើង") == "km"
    assert detect_language("VPS មិនអាចភ្ជាប់ internet បាន ពិនិត្យ gateway") == "mixed"
    assert detect_language("12345") == "unknown"


def test_khmer_clusters_keep_marks_attached():
    clusters = khmer_clusters("ភ្ជាប់")
    assert "".join(clusters) == "ភ្ជាប់"
    assert all(c for c in clusters)


def test_khmer_keyword_tokens_are_ascii_and_stable():
    a = khmer_keyword_tokens("ទំហំថាសពេញ")
    b = khmer_keyword_tokens("ទំហំថាសពេញ")
    assert a == b and a
    assert all(t.isascii() and t.startswith("km") for t in a)
    # A query that is a substring of indexed text shares bigram tokens with it.
    doc = set(khmer_keyword_tokens("រោគសញ្ញា៖ ទំហំថាសពេញ ហើយ"))
    assert set(khmer_keyword_tokens("ថាសពេញ")) <= doc


def test_technical_tokens_and_keyword_aux():
    toks = technical_tokens("Error ERR-VPC-1042 on 10.20.1.5/24 and ERR_CONNECTION_REFUSED, port 2222")
    assert "ERR-VPC-1042" in toks and "10.20.1.5/24" in toks and "ERR_CONNECTION_REFUSED" in toks and "port2222" in toks
    aux = keyword_aux("ERR-VPC-1042 ទំហំថាស")
    assert all(t.isascii() for t in aux.split())


def test_sentence_split_handles_khmer_punctuation():
    parts = split_sentences("ពិនិត្យច្រក 22។ ចាប់ផ្ដើម sshd ឡើងវិញ។ Then retry.")
    assert len(parts) == 3
