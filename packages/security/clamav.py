"""Minimal clamd client using the INSTREAM command over TCP (no third-party dependency)."""
from __future__ import annotations

import socket
import struct
from dataclasses import dataclass
from typing import BinaryIO

CHUNK = 64 * 1024


class ScannerUnavailable(RuntimeError):
    pass


@dataclass
class ScanResult:
    clean: bool
    signature: str | None
    raw: str
    engine: str | None = None


class ClamdClient:
    def __init__(self, host: str, port: int = 3310, timeout: float = 120.0):
        self.host, self.port, self.timeout = host, port, timeout

    def _connect(self) -> socket.socket:
        try:
            return socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as exc:
            raise ScannerUnavailable(f"clamd unreachable at {self.host}:{self.port}: {exc}") from exc

    def _command(self, cmd: bytes) -> str:
        with self._connect() as s:
            s.sendall(b"z" + cmd + b"\0")
            return self._recv(s)

    @staticmethod
    def _recv(s: socket.socket) -> str:
        data = b""
        while True:
            part = s.recv(4096)
            if not part:
                break
            data += part
            if data.endswith(b"\0"):
                break
        return data.rstrip(b"\0").decode("utf-8", "replace").strip()

    def ping(self) -> bool:
        return self._command(b"PING") == "PONG"

    def version(self) -> str:
        return self._command(b"VERSION")

    def scan_stream(self, stream: BinaryIO) -> ScanResult:
        with self._connect() as s:
            s.sendall(b"zINSTREAM\0")
            while chunk := stream.read(CHUNK):
                s.sendall(struct.pack("!L", len(chunk)) + chunk)
            s.sendall(struct.pack("!L", 0))
            reply = self._recv(s)
        # "stream: OK" | "stream: Eicar-Test-Signature FOUND" | "INSTREAM size limit exceeded. ERROR"
        if reply.endswith("OK"):
            return ScanResult(clean=True, signature=None, raw=reply)
        if reply.endswith("FOUND"):
            sig = reply.split(":", 1)[-1].rsplit("FOUND", 1)[0].strip()
            return ScanResult(clean=False, signature=sig, raw=reply)
        raise ScannerUnavailable(f"clamd scan error: {reply[:200]}")
