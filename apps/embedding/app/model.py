"""Model loading and inference for BGE-M3 dense embeddings on CPU.

The model is loaded only from the prepared local directory. Runtime downloads are disabled
through HF_HUB_OFFLINE / TRANSFORMERS_OFFLINE and `local_files_only=True`.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .config import Settings

log = logging.getLogger("rag.embedding")


class ModelNotReady(RuntimeError):
    pass


class ModelIntegrityError(RuntimeError):
    pass


@dataclass
class ModelInfo:
    key: str
    name: str
    revision: str
    dimension: int
    max_tokens: int
    normalization: str
    pooling: str
    weights_sha256: str | None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


class EmbeddingModel:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._model = None
        self._tokenizer = None
        self._lock = threading.Lock()
        self.info: ModelInfo | None = None
        self.load_error: str | None = None
        self.loaded_at: float | None = None

    @property
    def ready(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        """Load the prepared model. Safe to call from a background thread."""
        s = self.settings
        model_dir = s.model_dir
        marker = model_dir / ".prepared.json"
        try:
            if not marker.exists():
                raise ModelIntegrityError(
                    f"Model not prepared at {model_dir}. Run `make model-prepare` (rag-model-init)."
                )
            prepared = json.loads(marker.read_text())
            if prepared.get("revision") != s.revision:
                raise ModelIntegrityError("Prepared model revision does not match the pinned revision.")
            weights = model_dir / "model.safetensors"
            if not weights.exists():
                raise ModelIntegrityError("model.safetensors missing; re-run model preparation.")
            if s.verify_on_start:
                t0 = time.time()
                digest = _sha256(weights)
                if digest != prepared.get("weights_sha256"):
                    raise ModelIntegrityError("Weights checksum mismatch; refusing to load.")
                log.info("weights checksum verified in %.1fs", time.time() - t0)

            import torch
            from sentence_transformers import SentenceTransformer

            torch.set_num_threads(max(1, s.torch_threads))
            t0 = time.time()
            model = SentenceTransformer(str(model_dir), device="cpu", local_files_only=True)
            model.max_seq_length = s.max_tokens
            model.eval()
            dim = int(model.get_sentence_embedding_dimension())
            manifest = s.manifest
            if dim != int(manifest["dimension"]):
                raise ModelIntegrityError(f"Unexpected embedding dimension {dim}")
            self._model = model
            self._tokenizer = model.tokenizer
            self.info = ModelInfo(
                key=s.model_key,
                name=manifest["repo_id"],
                revision=s.revision,
                dimension=dim,
                max_tokens=s.max_tokens,
                normalization="l2",
                pooling=manifest.get("pooling", "cls"),
                weights_sha256=prepared.get("weights_sha256"),
            )
            self.loaded_at = time.time()
            log.info("model %s@%s loaded in %.1fs (dim=%d)", s.model_key, s.revision[:12], time.time() - t0, dim)
        except Exception as exc:  # noqa: BLE001 - surfaced through /ready
            self.load_error = f"{type(exc).__name__}: {exc}"
            log.error("model load failed: %s", self.load_error)

    def count_tokens(self, texts: list[str]) -> list[int]:
        if self._tokenizer is None:
            raise ModelNotReady("model not loaded")
        enc = self._tokenizer(texts, add_special_tokens=True, truncation=False)
        return [len(ids) for ids in enc["input_ids"]]

    def encode(self, texts: list[str], normalize: bool = True) -> np.ndarray:
        if self._model is None:
            raise ModelNotReady("model not loaded")
        with self._lock:
            vecs = self._model.encode(
                texts,
                batch_size=self.settings.encode_batch_size,
                normalize_embeddings=normalize,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        return np.asarray(vecs, dtype=np.float32)
