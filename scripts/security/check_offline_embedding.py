#!/usr/bin/env python3
"""Run INSIDE rag-embedding: proves the inference container is offline and configured for
offline model loading. Exit code 0 = offline as required."""
import os
import socket
import sys

failures = []
for var in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
    if os.getenv(var) != "1":
        failures.append(f"{var} is not 1")
for host, port in (("huggingface.co", 443), ("1.1.1.1", 443), ("8.8.8.8", 53)):
    try:
        socket.create_connection((host, port), timeout=4).close()
        failures.append(f"outbound connection to {host}:{port} succeeded")
    except OSError:
        pass
if failures:
    print("NOT OFFLINE: " + "; ".join(failures))
    sys.exit(1)
print("offline: no outbound connectivity, hub downloads disabled")
