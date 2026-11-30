#!/usr/bin/env python3
"""Create .env from .env.example with random development secrets (stdlib only; runs in a container)."""
import re
import secrets
import sys
from pathlib import Path

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
if dst.exists():
    print(f"{dst} exists; leaving it unchanged")
    sys.exit(0)
text = src.read_text()
def repl(m):
    key = m.group(1)
    if key == "RAG_DEV_USER_PASSWORD":
        return f"{key}=Dev-{secrets.token_urlsafe(12)}"
    return f"{key}={secrets.token_urlsafe(24)}"
text = re.sub(r"^([A-Z0-9_]+)=change-me[-\w]*$", repl, text, flags=re.M)
dst.write_text(text)
dst.chmod(0o600)
print(f"created {dst} with random development secrets")
