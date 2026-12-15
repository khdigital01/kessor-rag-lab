#!/usr/bin/env python3
"""Generate a self-signed TLS certificate for the development HTTPS listener (if absent).
Production mounts real certificates instead (see docs/deployment.md)."""
from __future__ import annotations

import datetime as dt
import ipaddress
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

out = Path(sys.argv[1] if len(sys.argv) > 1 else "/certs")
crt, key = out / "tls.crt", out / "tls.key"
if crt.exists() and key.exists():
    print("development certificate exists")
    sys.exit(0)
out.mkdir(parents=True, exist_ok=True)
k = ec.generate_private_key(ec.SECP256R1())
name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost"),
                  x509.NameAttribute(NameOID.ORGANIZATION_NAME, "KESSOR RAG Lab development")])
now = dt.datetime.now(dt.UTC)
cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.DNSName("rag-proxy"),
                                                    x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
        .sign(k, hashes.SHA256()))
key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
crt.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
key.chmod(0o640)
print("development certificate created")
