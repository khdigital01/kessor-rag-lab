"""Extraction quality (scanned PDFs, repeated headers/footers) and the Tokenizer Inspector."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("pdfplumber")

from parsers.base import ParseOptions, parse_file  # noqa: E402
from parsers.pdf_parser import strip_repeated_lines  # noqa: E402
from parsers.postprocess import require_extracted_text  # noqa: E402
from security.file_validation import FileRejected  # noqa: E402


def _image_only_pdf(tmp_path: Path) -> Path:
    from PIL import Image, ImageDraw
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    img = Image.new("RGB", (1400, 300), "white")
    ImageDraw.Draw(img).text((40, 100), "MYSQL REFUSES CONNECTIONS ON PORT 3306", fill="black", font_size=60)
    img_path = tmp_path / "scan.png"
    img.save(img_path)
    pdf = tmp_path / "scan.pdf"
    c = canvas.Canvas(str(pdf), pagesize=A4)
    c.drawImage(str(img_path), 40, 600, width=520, height=110)
    c.save()
    return pdf


def test_image_only_pdf_without_ocr_is_rejected_not_empty_success(tmp_path):
    doc = parse_file(_image_only_pdf(tmp_path), "pdf", ParseOptions(ocr_enabled=False))
    assert doc.text.strip() == "" and doc.metadata["scanned_pages"] == [1]
    with pytest.raises(FileRejected) as exc:
        require_extracted_text(doc)
    assert exc.value.code == "ocr_required"


def test_text_document_passes_the_text_check(fixtures_dir):
    require_extracted_text(parse_file(fixtures_dir / "vps-troubleshooting.pdf", "pdf"))


def _paged_pdf(tmp_path: Path, pages: int = 4) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    pdf = tmp_path / "paged.pdf"
    c = canvas.Canvas(str(pdf), pagesize=A4)
    for n in range(1, pages + 1):
        c.setFont("Helvetica", 9)
        c.drawString(40, 810, "ExampleCloud Internal Runbook - synthetic")
        c.setFont("Helvetica", 11)
        c.drawString(40, 700, f"Step {n}: check that mysqld listens on port 3306 before restarting node db0{n}.")
        c.setFont("Helvetica", 9)
        c.drawString(40, 30, f"Page {n} of {pages}")
        c.showPage()
    c.save()
    return pdf


def test_repeated_headers_and_footers_are_removed(tmp_path):
    pdf = _paged_pdf(tmp_path)
    doc = parse_file(pdf, "pdf", ParseOptions(strip_repeated_lines=True))
    assert "Runbook - synthetic" not in doc.text and "Page 2 of 4" not in doc.text
    for n in range(1, 5):
        assert f"Step {n}:" in doc.text  # body text is kept
    assert {r["pages"] for r in doc.metadata["removed_headers_footers"]} == {4}
    kept = parse_file(pdf, "pdf", ParseOptions(strip_repeated_lines=False))
    assert "Page 2 of 4" in kept.text and "Runbook - synthetic" in kept.text


def test_strip_repeated_lines_needs_enough_pages():
    pages = [[{"text": "Header"}, {"text": f"body {i}"}] for i in range(2)]
    assert strip_repeated_lines(pages) == [] and len(pages[0]) == 2


# ----------------------------------------------------------------------------- tokenizer inspector

def _vocab(counter) -> list:  # noqa: ANN001
    data = json.loads(Path(counter._path).read_text(encoding="utf-8"))
    return data["model"]["vocab"]


def test_tokenizer_inspector_reads_real_ids_and_scores(counter):
    info = counter.inspect("MySQL refuses")
    vocab = _vocab(counter)
    assert info["model_type"] == "Unigram"
    pieces = [t for t in info["tokens"] if not t["special"]]
    assert pieces and info["content_token_count"] == len(pieces) == counter.count("MySQL refuses")
    for t in pieces:
        # the token ID is the position of the piece in model.vocab and the score is stored next to it
        assert vocab[t["id"]][0] == t["piece"]
        assert t["score"] == pytest.approx(vocab[t["id"]][1], abs=1e-6)
        assert t["text"] and "MySQL refuses"[t["start"]:t["end"]] == t["text"]
    # special tokens come from the tokenizer, not from assumptions
    specials = [t for t in info["tokens"] if t["special"]]
    assert [s["piece"] for s in specials] == ["<s>", "</s>"]
    assert info["token_count"] == len(pieces) + 2
    assert counter.inspect("MySQL refuses", add_special_tokens=False)["token_count"] == len(pieces)


def test_tokenizer_inspector_khmer(counter):
    text = "មិនអាចភ្ជាប់ទៅ MySQL បានទេ"
    info = counter.inspect(text, add_special_tokens=False)
    khmer_pieces = [t["piece"] for t in info["tokens"] if any("ក" <= ch <= "៿" for ch in t["piece"])]
    assert khmer_pieces, "Khmer text must produce Khmer pieces, not <unk>"
    assert all(t["id"] != 3 for t in info["tokens"]), "no <unk> tokens"
    assert "".join(t["text"] for t in info["tokens"]).replace(" ", "") == text.replace(" ", "")
