"""Chunking engine: strategies, configuration validation, duplicate detection and statistics."""
from .config import STRATEGY_INFO, ChunkingConfig, ChunkingConfigError
from .engine import ChunkingResult, run_chunking

__all__ = ["STRATEGY_INFO", "ChunkingConfig", "ChunkingConfigError", "ChunkingResult", "run_chunking"]
