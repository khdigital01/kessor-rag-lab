"""Shared fixtures for unit tests (no running services needed except the tokenizer files,
which live in the model volume mounted at /models)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "documents"
TOKENIZER_DIR = os.getenv("TOKENIZER_DIR", "/models/tokenizers/bge-m3")


@pytest.fixture(scope="session")
def counter():
    from shared.tokenizer import TokenCounter

    if not (Path(TOKENIZER_DIR) / "tokenizer.json").exists():
        pytest.skip("BGE-M3 tokenizer not prepared (run make model-prepare)")
    return TokenCounter(TOKENIZER_DIR)


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES


def make_doc(markdown: str):
    from parsers.text_parser import parse_markdown

    return parse_markdown(markdown)
