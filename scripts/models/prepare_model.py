#!/usr/bin/env python3
"""Prepare the pinned embedding model for offline CPU inference.

Runs once in the `rag-model-init` one-shot container (the only container that is allowed
to reach huggingface.co). Steps:
  1. Download every file listed in the manifest at the pinned revision.
  2. Verify each file: SHA-256 for LFS artifacts, git blob SHA-1 for small files, and size.
  3. Convert pytorch_model.bin (pickle) to model.safetensors so runtime never unpickles.
  4. Copy tokenizer files to /models/tokenizers/<key>/ for the API and worker.
  5. Write .prepared.json with the revision and the safetensors SHA-256.

Re-running is idempotent: a verified, prepared model is left untouched.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
import urllib.request
from pathlib import Path

MANIFEST = Path(os.getenv("EMBED_MANIFEST", Path(__file__).with_name("bge-m3.manifest.json")))
MODEL_ROOT = Path(os.getenv("MODEL_ROOT", "/models"))
HF_ENDPOINT = os.getenv("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
TOKENIZER_FILES = ["tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "sentencepiece.bpe.model"]


def log(msg: str) -> None:
    print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "msg": msg}), flush=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def git_blob_sha1(path: Path) -> str:
    data = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # noqa: S324 - git object id


def verify(path: Path, spec: dict) -> bool:
    if not path.exists() or path.stat().st_size != spec["size"]:
        return False
    if "sha256" in spec:
        return sha256_file(path) == spec["sha256"]
    if "git_blob_sha1" in spec:
        return git_blob_sha1(path) == spec["git_blob_sha1"]
    return False


def download(url: str, dest: Path, expected_size: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "kessor-rag-lab-model-prepare/1.0"})  # noqa: S310 - https hub URL
    with urllib.request.urlopen(req, timeout=60) as resp, tmp.open("wb") as out:  # noqa: S310 - fixed https host
        done, last = 0, time.time()
        while chunk := resp.read(4 * 1024 * 1024):
            out.write(chunk)
            done += len(chunk)
            if time.time() - last > 10:
                log(f"  {dest.name}: {done / 1e6:.0f}/{expected_size / 1e6:.0f} MB")
                last = time.time()
    tmp.replace(dest)


def main() -> int:
    manifest = json.loads(MANIFEST.read_text())
    key, repo, rev = manifest["model_key"], manifest["repo_id"], manifest["revision"]
    target = MODEL_ROOT / key / rev
    marker = target / ".prepared.json"
    weights = target / "model.safetensors"

    if marker.exists() and weights.exists():
        prepared = json.loads(marker.read_text())
        if prepared.get("revision") == rev and sha256_file(weights) == prepared.get("weights_sha256"):
            log(f"{repo}@{rev[:12]} already prepared and verified; nothing to do")
            _copy_tokenizer(target, key)
            return 0
        log("existing preparation failed verification; preparing again")

    staging = target / ".staging"
    staging.mkdir(parents=True, exist_ok=True)
    for spec in manifest["files"]:
        dest = staging / spec["path"]
        if verify(dest, spec):
            log(f"ok (cached) {spec['path']}")
            continue
        url = f"{HF_ENDPOINT}/{repo}/resolve/{rev}/{spec['path']}"
        log(f"downloading {spec['path']} ({spec['size'] / 1e6:.1f} MB)")
        download(url, dest, spec["size"])
        if not verify(dest, spec):
            log(f"INTEGRITY FAILURE for {spec['path']}; deleting")
            dest.unlink(missing_ok=True)
            return 2
        log(f"verified {spec['path']}")

    log("converting pytorch_model.bin to safetensors (weights_only load)")
    import torch
    from safetensors.torch import save_file

    state = torch.load(staging / "pytorch_model.bin", map_location="cpu", weights_only=True)
    state = {k: v.contiguous() for k, v in state.items()}
    save_file(state, str(staging / "model.safetensors"), metadata={"format": "pt", "source_revision": rev})
    del state
    (staging / "pytorch_model.bin").unlink()

    # Promote staging -> target atomically per file.
    for item in staging.rglob("*"):
        if item.is_file():
            rel = item.relative_to(staging)
            out = target / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            item.replace(out)
    shutil.rmtree(staging, ignore_errors=True)

    digest = sha256_file(weights)
    marker.write_text(
        json.dumps(
            {
                "model_key": key,
                "repo_id": repo,
                "revision": rev,
                "weights_file": "model.safetensors",
                "weights_sha256": digest,
                "source_weights_sha256": next(f["sha256"] for f in manifest["files"] if f["path"] == "pytorch_model.bin"),
                "dimension": manifest["dimension"],
                "prepared_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            indent=2,
        )
    )
    _copy_tokenizer(target, key)
    log(f"prepared {repo}@{rev[:12]} at {target} (safetensors sha256 {digest[:16]}...)")
    return 0


def _copy_tokenizer(target: Path, key: str) -> None:
    tok_dir = MODEL_ROOT / "tokenizers" / key
    tok_dir.mkdir(parents=True, exist_ok=True)
    for name in TOKENIZER_FILES:
        src = target / name
        if src.exists():
            shutil.copy2(src, tok_dir / name)
    (tok_dir / "REVISION").write_text(target.name)
    log(f"tokenizer files available at {tok_dir}")


if __name__ == "__main__":
    sys.exit(main())
