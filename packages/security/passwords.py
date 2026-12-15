"""Password hashing and policy for local accounts (Python standard library only).

Hash format: ``pbkdf2_sha256$<iterations>$<salt b64>$<hash b64>`` with 600,000 iterations
(OWASP 2023 recommendation for PBKDF2-HMAC-SHA256) and a 16-byte random salt. Verification is
constant-time. `needs_rehash` lets the work factor be raised later without a reset.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

ALGORITHM = "pbkdf2_sha256"
ITERATIONS = 600_000
MIN_LENGTH = 12
MAX_LENGTH = 128

# Small blocklist of passwords that satisfy the length rule but are trivially guessable.
COMMON = {
    "password1234", "password12345", "password123456", "passw0rd1234", "qwerty123456", "qwertyuiop12",
    "123456789012", "1234567890123", "iloveyou1234", "welcome12345", "admin1234567", "administrator",
    "changeme1234", "letmein12345", "askbase12345", "askbase123456", "kessor123456", "kessorraglab", "kessorrag1234", "knowledge1234", "cambodia1234",
}


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def hash_password(password: str, iterations: int = ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"{ALGORITHM}${iterations}${_b64(salt)}${_b64(dk)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_b64, hash_b64 = encoded.split("$")
        if algorithm != ALGORITHM:
            return False
        expected = base64.b64decode(hash_b64)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt_b64), int(iterations))
        return hmac.compare_digest(dk, expected)
    except (ValueError, TypeError):
        return False


# Verified against when the username does not exist, so response time does not reveal it.
DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def needs_rehash(encoded: str) -> bool:
    try:
        algorithm, iterations, _, _ = encoded.split("$")
        return algorithm != ALGORITHM or int(iterations) < ITERATIONS
    except ValueError:
        return True


def password_problems(password: str, username: str = "", email: str | None = None) -> list[str]:
    """NIST SP 800-63B style checks: length and blocklist, no composition rules."""
    problems = []
    if len(password) < MIN_LENGTH:
        problems.append(f"Use at least {MIN_LENGTH} characters")
    if len(password) > MAX_LENGTH:
        problems.append(f"Use at most {MAX_LENGTH} characters")
    lowered = password.lower()
    if lowered in COMMON:
        problems.append("This password is too common")
    if len(set(password)) < 4:
        problems.append("Use more different characters")
    for ident in (username, (email or "").split("@")[0]):
        if ident and len(ident) >= 3 and ident.lower() in lowered:
            problems.append("The password must not contain your username or email")
            break
    return problems


def generate_temporary_password() -> str:
    """Readable random password (about 96 bits) for first sign-in or resets."""
    return "-".join(secrets.token_urlsafe(6) for _ in range(3))
