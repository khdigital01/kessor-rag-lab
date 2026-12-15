#!/usr/bin/env python3
"""Model inventory (JSON on stdout). Run inside rag-embedding:  make model-inventory

Reads the pinned manifest, the prepared-model record and the tokenizer files from the model volume.
The weights hash is the one verified at load time (recomputing 2.2 GB on every run is unnecessary);
the tokenizer hash is computed now.
"""
from __future__ import annotations

import hashlib
import json
import os
from importlib import metadata
from pathlib import Path

ROOT = Path(os.getenv("MODEL_ROOT", "/models"))
MANIFEST = Path("/app/scripts/models/bge-m3.manifest.json")


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main() -> None:
    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    rev = manifest.get("revision", "")
    model_dir = ROOT / manifest.get("model_key", "bge-m3") / rev
    prepared = json.loads((model_dir / ".prepared.json").read_text()) if (model_dir / ".prepared.json").exists() else {}
    tok = ROOT / "tokenizers" / manifest.get("model_key", "bge-m3") / "tokenizer.json"
    expected_tok = next((f.get("sha256") for f in manifest.get("files", []) if f["path"] == "tokenizer.json"), None)
    tok_hash = sha256(tok) if tok.exists() else None
    runtime = {}
    for pkg in ("torch", "sentence-transformers", "transformers", "tokenizers", "safetensors", "numpy", "fastapi"):
        try:
            runtime[pkg] = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            runtime[pkg] = None
    inventory = {
        "generated_by": "scripts/security/model_inventory.py",
        "models": [{
            "name": manifest.get("repo_id"),
            "type": "dense text embedding (XLM-RoBERTa encoder, CLS pooling, L2-normalized)",
            "role": "retrieval: document and query embeddings",
            "source": f"https://huggingface.co/{manifest.get('repo_id')} (downloaded once by rag-model-init)",
            "revision": rev,
            "license": manifest.get("license"),
            "dimension": manifest.get("dimension"),
            "max_tokens": manifest.get("max_tokens"),
            "weights": {"file": prepared.get("weights_file"), "format": "safetensors (converted from the pinned pytorch_model.bin)",
                        "sha256": prepared.get("weights_sha256"), "source_file_sha256": prepared.get("source_weights_sha256"),
                        "verified": "at every service start against .prepared.json"},
            "tokenizer": {"file": "tokenizer.json", "revision": rev, "sha256": tok_hash, "manifest_sha256": expected_tok,
                          "matches_manifest": bool(tok_hash and expected_tok and tok_hash == expected_tok)},
            "download_date": prepared.get("prepared_at"),
            "remote_code": "not executed (trust_remote_code is never enabled)",
            "runtime": runtime,
            "network": "inference container has no network egress (ai_network is internal)",
        }],
        "generative_models": "none deployed by default (LLM_ENABLED=false). A local model pulled with `make llm-pull` "
                             "must be added here with its name, digest and license before use.",
    }
    print(json.dumps(inventory, indent=2))


if __name__ == "__main__":
    main()
