"""BGE-M3-compatible tokenizer (XLM-RoBERTa SentencePiece) for real token counts.

Loaded from the tokenizer files written by model preparation (/models/tokenizers/bge-m3),
mounted read-only into rag-api and rag-worker. Character counts are never used as token counts.
"""
from __future__ import annotations

import threading
from functools import lru_cache
from pathlib import Path

from tokenizers import Tokenizer

from .config import get_settings


class TokenizerUnavailable(RuntimeError):
    pass


class TokenCounter:
    SPECIAL_TOKENS = 2  # <s> ... </s> added by the model

    def __init__(self, tokenizer_dir: str | Path):
        path = Path(tokenizer_dir) / "tokenizer.json"
        if not path.exists():
            raise TokenizerUnavailable(
                f"Tokenizer not found at {path}. Run `make model-prepare` before chunking."
            )
        self._tok = Tokenizer.from_file(str(path))
        self._tok.no_truncation()
        self._tok.no_padding()
        self._lock = threading.Lock()
        rev = Path(tokenizer_dir) / "REVISION"
        self.revision = rev.read_text().strip() if rev.exists() else None
        self.name = Path(tokenizer_dir).name

    def count(self, text: str) -> int:
        """Content tokens, excluding the two special tokens."""
        if not text:
            return 0
        return len(self._tok.encode(text, add_special_tokens=False).ids)

    def count_many(self, texts: list[str]) -> list[int]:
        if not texts:
            return []
        return [len(e.ids) for e in self._tok.encode_batch(texts, add_special_tokens=False)]

    def offsets(self, text: str) -> list[tuple[int, int]]:
        """Character offsets (start, end) of every content token."""
        enc = self._tok.encode(text, add_special_tokens=False)
        return [tuple(o) for o in enc.offsets]


@lru_cache
def get_token_counter() -> TokenCounter:
    return TokenCounter(get_settings().tokenizer_dir)
