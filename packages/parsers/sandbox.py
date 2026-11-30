"""Run a parser in a separate, resource-limited process.

The worker never parses untrusted files in its own process. The child process gets:
  * RLIMIT_AS (address space) and RLIMIT_CPU limits,
  * RLIMIT_FSIZE so it cannot write large files, RLIMIT_NOFILE, RLIMIT_CORE=0,
  * a scrubbed environment (no database, storage or broker credentials),
  * a wall-clock timeout after which it is killed.
The container itself runs as a non-root user with a read-only root filesystem, dropped Linux
capabilities and no-new-privileges. For stronger isolation in production, run this entry
point in a dedicated network-less container (documented in docs/security.md).

Usage (child):  python -m parsers.sandbox <input_path> <kind> <output_json> <options_json>
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SAFE_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "TESSDATA_PREFIX", "OMP_THREAD_LIMIT", "HOME")


class SandboxError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _limits(memory_mb: int, cpu_s: int):  # noqa: ANN202
    def apply() -> None:
        import resource

        mem = memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 5))
        resource.setrlimit(resource.RLIMIT_FSIZE, (512 * 1024 * 1024, 512 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.setsid()

    return apply


def run_sandboxed(input_path: str, kind: str, output_path: str, options: dict, memory_mb: int, timeout_s: int) -> dict:
    env = {k: os.environ[k] for k in SAFE_ENV_KEYS if k in os.environ}
    env["OMP_THREAD_LIMIT"] = "1"
    env["PYTHONPATH"] = os.environ.get("PYTHONPATH", "/app/packages")
    env["PYTHONSAFEPATH"] = "1"  # never import modules from the working directory
    cmd = [sys.executable, "-m", "parsers.sandbox", input_path, kind, output_path, json.dumps(options)]
    workdir = tempfile.mkdtemp(prefix="parse-cwd-")
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            cmd,
            env=env,
            cwd=workdir,
            capture_output=True,
            timeout=timeout_s,
            preexec_fn=_limits(memory_mb, timeout_s),  # noqa: PLW1509
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise SandboxError("parser_timeout", f"Parsing exceeded {timeout_s}s") from exc
    finally:
        os.rmdir(workdir)
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["unknown error"]
        try:
            err = json.loads(tail[0])
            raise SandboxError(err.get("code", "parser_failed"), err.get("message", "Parser failed"))
        except (ValueError, AttributeError):
            pass
        if proc.returncode < 0 or "MemoryError" in tail[0]:
            raise SandboxError("parser_resource_limit", "Parser exceeded its memory or CPU limit")
        raise SandboxError("parser_failed", f"Parser failed (exit {proc.returncode})")
    return json.loads(Path(output_path).read_text())


def _child_main(argv: list[str]) -> int:
    from parsers.base import ParseError, ParseOptions, parse_file  # noqa: PLC0415
    from parsers.postprocess import enrich  # noqa: PLC0415

    input_path, kind, output_path, options_json = argv
    try:
        opts = ParseOptions(**json.loads(options_json))
        doc = enrich(parse_file(input_path, kind, opts))
        Path(output_path).write_text(json.dumps(doc.to_dict(), ensure_ascii=False))
        return 0
    except ParseError as exc:
        sys.stderr.write(json.dumps({"code": exc.code, "message": str(exc)}) + "\n")
        return 2
    except MemoryError:
        sys.stderr.write(json.dumps({"code": "parser_resource_limit", "message": "Parser ran out of memory"}) + "\n")
        return 3
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(json.dumps({"code": "parser_failed", "message": f"{type(exc).__name__}"}) + "\n")
        return 1


if __name__ == "__main__":
    sys.exit(_child_main(sys.argv[1:]))
