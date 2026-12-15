"""BGE-M3-compatible tokenizer (XLM-RoBERTa SentencePiece) for real token counts.

Loaded from the tokenizer files written by model preparation (/models/tokenizers/bge-m3),
mounted read-only into rag-api and rag-worker. Character counts are never used as token counts.
"""
from __future__ import annotations

import json
import threading
from array import array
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
        self._path = path
        self._tok = Tokenizer.from_file(str(path))
        self._tok.no_truncation()
        self._tok.no_padding()
        self._lock = threading.Lock()
        self._scores: array | None = None
        self._model_type: str | None = None
        self._special: list[dict] | None = None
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

    # ---------------------------------------------------------------- inspector (learning lab)
    def _vocab_scores(self) -> tuple[array, str]:
        """Unigram log-probability scores, indexed by token ID, read from tokenizer.json.

        In a Unigram `tokenizer.json`, `model.vocab` is an array of [piece, score] pairs. The
        array position is the token ID; the score is the learned log probability of the piece.
        """
        with self._lock:
            if self._scores is None:
                data = json.loads(self._path.read_text(encoding="utf-8"))
                model = data.get("model", {})
                self._model_type = model.get("type", "unknown")
                vocab = model.get("vocab") or []
                scores = array("d")
                if self._model_type == "Unigram":
                    scores.extend(float(score) for _piece, score in vocab)
                self._scores = scores
                self._special = sorted(
                    ({"id": t["id"], "token": t["content"]} for t in data.get("added_tokens", []) if t.get("special")),
                    key=lambda t: t["id"],
                )
                del data, vocab
        return self._scores, self._model_type

    def inspect(self, text: str, add_special_tokens: bool = True) -> dict:
        """Real segmentation of `text`: pieces, IDs, offsets and Unigram scores from the tokenizer files."""
        scores, model_type = self._vocab_scores()
        enc = self._tok.encode(text, add_special_tokens=add_special_tokens)
        normalized = self._tok.normalizer.normalize_str(text) if self._tok.normalizer else text
        tokens = []
        for tid, piece, (start, end), special in zip(enc.ids, enc.tokens, enc.offsets, enc.special_tokens_mask, strict=True):
            marker_only = piece.strip("\u2581") == ""  # a lone word-start marker covers no characters
            tokens.append({
                "id": tid, "piece": piece, "special": bool(special), "word_start_marker": marker_only and not special,
                "score": round(scores[tid], 6) if 0 <= tid < len(scores) else None,
                "start": None if special or marker_only else start, "end": None if special or marker_only else end,
                "text": "" if special or marker_only else text[start:end],
            })
        content = [t for t in tokens if not t["special"]]
        return {
            "model_type": model_type,
            "normalized_text": normalized,
            "tokens": tokens,
            "token_count": len(tokens),
            "content_token_count": len(content),
            "special_token_count": len(tokens) - len(content),
            "segmentation_log_probability": round(sum(t["score"] or 0.0 for t in content), 6),
            "vocabulary_size": self._tok.get_vocab_size(with_added_tokens=True),
            "special_tokens": list(self._special or []),
        }


@lru_cache
def get_token_counter() -> TokenCounter:
    return TokenCounter(get_settings().tokenizer_dir)
