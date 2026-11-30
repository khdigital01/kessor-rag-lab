"""Upload validation, SSRF guard and sensitive-content detection (no services needed)."""
from __future__ import annotations

import io
import zipfile

import pytest

from security.file_validation import FileRejected, ZipLimits, neutralize_spreadsheet_formula, validate_file
from security.sensitive import scan, summarize
from security.ssrf import OutboundPolicy, SSRFBlocked, validate_url

MB = 1024 * 1024


def _write(tmp_path, name, data: bytes):
    p = tmp_path / name
    p.write_bytes(data)
    return p


def _docx_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in entries.items():
            z.writestr(k, v)
    return buf.getvalue()


def test_rejects_unsupported_extension(tmp_path):
    with pytest.raises(FileRejected) as e:
        validate_file(_write(tmp_path, "run.exe", b"MZ\x90\x00"), "run.exe", 10 * MB)
    assert e.value.code == "unsupported_type"


def test_rejects_fake_pdf(tmp_path):
    with pytest.raises(FileRejected) as e:
        validate_file(_write(tmp_path, "x.pdf", b"<html>not a pdf</html>"), "x.pdf", 10 * MB)
    assert e.value.code == "signature_mismatch"


def test_rejects_executable_disguised_as_text(tmp_path):
    with pytest.raises(FileRejected):
        validate_file(_write(tmp_path, "notes.txt", b"MZ\x90\x00\x03\x00\x00\x00"), "notes.txt", 10 * MB)


def test_rejects_oversized_and_empty(tmp_path):
    with pytest.raises(FileRejected) as e:
        validate_file(_write(tmp_path, "a.txt", b"x" * 2048), "a.txt", 1024)
    assert e.value.code == "file_too_large"
    with pytest.raises(FileRejected) as e:
        validate_file(_write(tmp_path, "b.txt", b""), "b.txt", 1024)
    assert e.value.code == "empty_file"


def test_rejects_zip_bomb_docx(tmp_path):
    data = _docx_zip({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"0" * (60 * MB)})
    with pytest.raises(FileRejected) as e:
        validate_file(_write(tmp_path, "bomb.docx", data), "bomb.docx", 25 * MB, ZipLimits(max_uncompressed_bytes=50 * MB, max_ratio=100))
    assert e.value.code == "archive_bomb"


def test_rejects_macro_enabled_document(tmp_path):
    data = _docx_zip({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<w:document/>", "word/vbaProject.bin": b"\x00"})
    with pytest.raises(FileRejected) as e:
        validate_file(_write(tmp_path, "m.docx", data), "m.docx", 25 * MB)
    assert e.value.code == "macro_detected"


def test_rejects_path_traversal_in_archive(tmp_path):
    data = _docx_zip({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"x", "../../evil.sh": b"x"})
    with pytest.raises(FileRejected) as e:
        validate_file(_write(tmp_path, "t.docx", data), "t.docx", 25 * MB)
    assert e.value.code == "archive_path_traversal"


def test_rejects_invalid_json_and_binary_text(tmp_path):
    with pytest.raises(FileRejected):
        validate_file(_write(tmp_path, "a.json", b"{not json"), "a.json", MB)
    with pytest.raises(FileRejected):
        validate_file(_write(tmp_path, "a.md", b"abc\x00def"), "a.md", MB)


def test_accepts_fixtures(fixtures_dir):
    for name in ("vps-troubleshooting.pdf", "vpc-configuration.docx", "firewall-ports.xlsx",
                 "waf-ddos.html", "support-tickets.json", "vps-guide-khmer.md", "vps-plans.csv"):
        info = validate_file(fixtures_dir / name, name, 25 * MB)
        assert info.kind


def test_csv_formula_injection_neutralized():
    assert neutralize_spreadsheet_formula("=HYPERLINK(\"http://x\")").startswith("'=")
    assert neutralize_spreadsheet_formula("+1") == "'+1"
    assert neutralize_spreadsheet_formula("normal") == "normal"


@pytest.mark.parametrize("url", [
    "http://169.254.169.254/latest/meta-data/",
    "http://127.0.0.1:8000/api",
    "http://localhost/",
    "http://10.0.0.5/",
    "http://[::1]/",
    "file:///etc/passwd",
    "gopher://example.com/",
    "http://user:pass@docs.example.com/",
    "http://docs.example.com:6379/",
])
def test_ssrf_blocks_internal_and_unsafe_urls(url):
    policy = OutboundPolicy(allowed_hosts=("docs.example.com", "169.254.169.254", "127.0.0.1", "10.0.0.5", "localhost", "::1"))
    with pytest.raises(SSRFBlocked):
        validate_url(url, policy)


def test_ssrf_requires_allow_list():
    with pytest.raises(SSRFBlocked):
        validate_url("https://93.184.215.14/", OutboundPolicy(allowed_hosts=()))


def test_sensitive_scan():
    text = "-----BEGIN RSA PRIVATE KEY-----\nabc\npassword=hunter2hunter\nmail ops@example.test card 4111 1111 1111 1111"
    s = summarize(scan(text))
    assert {"private_key", "password_assignment", "email", "payment_card"} <= set(s["counts"])
    assert "payment_card" in s["high_risk"]
    assert summarize(scan("password: ******** (redacted)"))["total"] == 0
