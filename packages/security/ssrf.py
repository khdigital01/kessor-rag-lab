"""SSRF protection for connectors that fetch remote URLs (approved websites, REST sources).

Rules:
  * http/https only, no embedded credentials, ports 80/443 unless explicitly allowed.
  * Host must be on the connector allow-list (exact host or *.suffix).
  * Every resolved address must be public: loopback, private, link-local (cloud metadata
    169.254.169.254), multicast, reserved and unspecified ranges are rejected unless
    private networks are explicitly allowed for an approved internal source.
  * The connected peer address is re-checked after connecting (DNS-rebinding defence),
    redirects are followed manually and re-validated, and response size is capped.
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

BLOCKED_HOSTNAMES = {"localhost", "metadata.google.internal", "metadata", "instance-data"}


class SSRFBlocked(ValueError):
    pass


@dataclass
class OutboundPolicy:
    allowed_hosts: tuple[str, ...] = ()
    allow_private: bool = False
    allowed_ports: tuple[int, ...] = (80, 443)
    max_bytes: int = 10 * 1024 * 1024
    max_redirects: int = 3
    timeout_s: float = 20.0


def _ip_allowed(ip: ipaddress._BaseAddress, allow_private: bool) -> bool:
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _ip_allowed(ip.ipv4_mapped, allow_private)
    if not ip.is_global:
        return allow_private and ip.is_private
    return True


def _host_allowed(host: str, allowed: tuple[str, ...]) -> bool:
    host = host.lower().rstrip(".")
    for entry in allowed:
        entry = entry.lower().strip()
        if not entry:
            continue
        if entry.startswith("*.") and (host.endswith(entry[1:]) and host != entry[2:]):
            return True
        if host == entry:
            return True
    return False


def validate_url(url: str, policy: OutboundPolicy) -> tuple[str, list[str]]:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise SSRFBlocked("Only http and https URLs are allowed")
    if parts.username or parts.password:
        raise SSRFBlocked("Credentials in URLs are not allowed")
    host = (parts.hostname or "").lower()
    if not host or host in BLOCKED_HOSTNAMES:
        raise SSRFBlocked("Host is not allowed")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if port not in policy.allowed_ports:
        raise SSRFBlocked(f"Port {port} is not allowed")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not _ip_allowed(literal, policy.allow_private):
            raise SSRFBlocked("Address is in a blocked range")
        if not _host_allowed(host, policy.allowed_hosts):
            raise SSRFBlocked("Host is not on the connector allow-list")
        return host, [host]
    if not _host_allowed(host, policy.allowed_hosts):
        raise SSRFBlocked("Host is not on the connector allow-list")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFBlocked("Host could not be resolved") from exc
    addrs = sorted({i[4][0] for i in infos})
    for a in addrs:
        if not _ip_allowed(ipaddress.ip_address(a), policy.allow_private):
            raise SSRFBlocked("Host resolves to a blocked address range")
    return host, addrs


def safe_fetch(url: str, policy: OutboundPolicy, headers: dict[str, str] | None = None) -> tuple[bytes, str, str]:
    """Fetch a URL under the policy. Returns (body, content_type, final_url)."""
    current = url
    with httpx.Client(timeout=policy.timeout_s, follow_redirects=False, trust_env=False) as client:
        for _ in range(policy.max_redirects + 1):
            validate_url(current, policy)
            with client.stream("GET", current, headers=headers or {"User-Agent": "kessor-rag-lab-connector/1.0"}) as resp:
                stream = resp.extensions.get("network_stream")
                if stream is not None:
                    peer = stream.get_extra_info("server_addr")
                    if peer and not _ip_allowed(ipaddress.ip_address(peer[0]), policy.allow_private):
                        raise SSRFBlocked("Connected peer is in a blocked range")
                if resp.status_code in (301, 302, 303, 307, 308):
                    current = urljoin(current, resp.headers.get("location", ""))
                    continue
                resp.raise_for_status()
                body = bytearray()
                for chunk in resp.iter_bytes():
                    body.extend(chunk)
                    if len(body) > policy.max_bytes:
                        raise SSRFBlocked("Response exceeds the size limit")
                return bytes(body), resp.headers.get("content-type", ""), current
    raise SSRFBlocked("Too many redirects")
