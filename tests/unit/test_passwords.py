"""Local account password hashing and policy."""
from __future__ import annotations

from security.passwords import (
    ITERATIONS,
    generate_temporary_password,
    hash_password,
    needs_rehash,
    password_problems,
    verify_password,
)


def test_hash_and_verify():
    h = hash_password("correct horse battery staple")
    assert h.startswith(f"pbkdf2_sha256${ITERATIONS}$")
    assert verify_password("correct horse battery staple", h)
    assert not verify_password("correct horse battery stapler", h)
    assert hash_password("same password 12") != hash_password("same password 12")  # random salt


def test_malformed_hash_never_verifies():
    for bad in ("", "plain", "md5$1$x$y", "pbkdf2_sha256$abc$x$y"):
        assert not verify_password("anything", bad)


def test_rehash_when_work_factor_is_lower():
    weak = hash_password("a long enough password", iterations=1000)
    assert needs_rehash(weak) and not needs_rehash(hash_password("a long enough password"))


def test_policy():
    assert password_problems("short") == ["Use at least 12 characters"]
    assert "This password is too common" in password_problems("password1234")
    assert any("username" in p for p in password_problems("mony.manager-2026!", username="mony.manager"))
    assert "Use more different characters" in password_problems("aaaaaaaaaaaaaaa")
    assert password_problems("blue river under the moon") == []


def test_temporary_password_meets_policy():
    for _ in range(20):
        pw = generate_temporary_password()
        assert password_problems(pw, "someone") == [] and len(pw) >= 20
