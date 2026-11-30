"""Configuration for the local embedding service (environment driven)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    model_key: str = field(default_factory=lambda: os.getenv("EMBED_MODEL_KEY", "bge-m3"))
    model_root: Path = field(default_factory=lambda: Path(os.getenv("MODEL_ROOT", "/models")))
    manifest_path: Path = field(
        default_factory=lambda: Path(os.getenv("EMBED_MANIFEST", "/app/scripts/models/bge-m3.manifest.json"))
    )
    max_batch_items: int = field(default_factory=lambda: _int("EMBED_MAX_BATCH_ITEMS", 64))
    encode_batch_size: int = field(default_factory=lambda: _int("EMBED_ENCODE_BATCH_SIZE", 8))
    max_tokens: int = field(default_factory=lambda: _int("EMBED_MAX_TOKENS", 8192))
    max_input_chars: int = field(default_factory=lambda: _int("EMBED_MAX_INPUT_CHARS", 60000))
    max_concurrency: int = field(default_factory=lambda: _int("EMBED_MAX_CONCURRENCY", 1))
    queue_timeout_s: int = field(default_factory=lambda: _int("EMBED_QUEUE_TIMEOUT_S", 60))
    request_timeout_s: int = field(default_factory=lambda: _int("EMBED_REQUEST_TIMEOUT_S", 300))
    torch_threads: int = field(default_factory=lambda: _int("EMBED_TORCH_THREADS", min(8, os.cpu_count() or 2)))
    verify_on_start: bool = field(default_factory=lambda: _bool("EMBED_VERIFY_ON_START", True))

    @property
    def manifest(self) -> dict:
        return json.loads(self.manifest_path.read_text())

    @property
    def revision(self) -> str:
        return os.getenv("EMBED_MODEL_REVISION") or self.manifest["revision"]

    @property
    def model_dir(self) -> Path:
        return self.model_root / self.model_key / self.revision


settings = Settings()
