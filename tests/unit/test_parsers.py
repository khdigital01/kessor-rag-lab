"""Document parsers against the synthetic fixtures (requires the worker image: pdfplumber,
python-docx, openpyxl, bs4, tesseract)."""
from __future__ import annotations

import pytest

pytest.importorskip("pdfplumber")

from parsers.base import ExtractedDocumentLoader, ParseOptions, parse_file  # noqa: E402
from parsers.postprocess import enrich  # noqa: E402


def test_pdf_pages_and_headings(fixtures_dir):
    doc = parse_file(fixtures_dir / "vps-troubleshooting.pdf", "pdf")
    heads = [b.text for b in doc.blocks if b.type == "heading"]
    assert "2. SSH Connection Failure" in heads and "5. DNS Resolution Failure" in heads
    assert len(doc.pages) >= 3 and doc.pages[0].page == 1
    ssh = next(b for b in doc.blocks if b.text == "2. SSH Connection Failure")
    assert ssh.page == 1
    dns = next(b for b in doc.blocks if b.text == "5. DNS Resolution Failure")
    assert dns.page >= 3
    assert doc.page_at(dns.start) == dns.page
    assert any(b.type == "list" for b in doc.blocks)


def test_docx_headings_lists_tables(fixtures_dir):
    doc = parse_file(fixtures_dir / "vpc-configuration.docx", "docx")
    types = {b.type for b in doc.blocks}
    assert {"heading", "paragraph", "list", "table"} <= types
    table = next(b for b in doc.blocks if b.type == "table")
    assert table.data["header"] == ["Subnet", "CIDR", "Type", "Route"]
    assert ["private-a", "10.20.11.0/24", "Private", "NAT gateway"] in table.data["rows"]
    route = next(b for b in doc.blocks if b.text == "Route conflicts")
    assert route.level == 2 and route.heading_path[-2:] == ["Subnets", "Route conflicts"]


def test_xlsx_sheets_headers_rows_and_formulas_not_evaluated(fixtures_dir):
    doc = parse_file(fixtures_dir / "firewall-ports.xlsx", "xlsx")
    assert doc.metadata["sheet_names"] == ["Firewall ports", "Totals"]
    assert doc.metadata["formula_cells"] == 1
    t = next(b for b in doc.blocks if b.type == "table" and b.sheet == "Firewall ports")
    assert t.data["header"][:3] == ["Service", "Protocol", "Port"]
    assert t.data["row_numbers"][0] == 2  # row numbers refer to the spreadsheet
    assert "COUNTIF" not in doc.text  # formula text is never copied or executed


def test_csv(fixtures_dir):
    doc = parse_file(fixtures_dir / "vps-plans.csv", "csv")
    t = next(b for b in doc.blocks if b.type == "table")
    assert t.data["header"] == ["plan", "vcpu", "memory_gb", "disk_gb", "bandwidth_tb"]
    assert len(t.data["rows"]) == 4


def test_html_removes_navigation_scripts_and_ads(fixtures_dir):
    doc = parse_file(fixtures_dir / "waf-ddos.html", "html")
    assert "Buy more bandwidth" not in doc.text
    assert "trackVisitor" not in doc.text and "document.write" not in doc.text
    assert "Pricing" not in doc.text and "Related:" not in doc.text
    heads = [(b.level, b.text) for b in doc.blocks if b.type == "heading"]
    assert (2, "DDoS mitigation") in heads and (3, "Rate limiting") in heads
    assert any(b.type == "table" for b in doc.blocks) and any(b.type == "list" for b in doc.blocks)


def test_json_tickets_preserve_ids_and_drop_personal_fields(fixtures_dir):
    doc = parse_file(fixtures_dir / "support-tickets.json", "json")
    tickets = [b for b in doc.blocks if b.type == "ticket"]
    assert [t.data["ticket_id"] for t in tickets][:2] == ["SYN-1001", "SYN-1002"]
    assert "synthetic.customer1@example.test" not in doc.text
    assert "Error codes: ERR-VPC-1042" in doc.text


def test_json_field_mapping(tmp_path):
    p = tmp_path / "custom.json"
    p.write_text('[{"key": "X-1", "issue": "Disk full", "fix": "Resize", "details": "df shows 100%"}, '
                 '{"key": "X-2", "issue": "DNS", "fix": "Set resolvers", "details": "no names"}]')
    doc = parse_file(p, "json", ParseOptions(json_field_map={"ticket_id": "key", "symptoms": "details"}))
    t = [b for b in doc.blocks if b.type == "ticket"]
    assert t[0].data["ticket_id"] == "X-1" and "Symptoms: df shows 100%" in t[0].text


def test_markdown_and_txt(fixtures_dir):
    md = parse_file(fixtures_dir / "kubernetes-troubleshooting.md", "markdown")
    assert [b.text for b in md.blocks if b.type == "heading"][1] == "Pod stuck in CrashLoopBackOff"
    txt = parse_file(fixtures_dir / "s3-faq.txt", "txt")
    assert "2. Access denied errors" in [b.text for b in txt.blocks if b.type == "heading"]


def test_khmer_markdown_is_preserved_and_detected(fixtures_dir):
    doc = enrich(parse_file(fixtures_dir / "vps-guide-khmer.md", "markdown"))
    assert "មិនអាចភ្ជាប់ទៅ VPS តាមរយៈ SSH បាន" in [b.text for b in doc.blocks if b.type == "heading"]
    assert doc.metadata["language"] in ("km", "mixed")
    assert doc.metadata["khmer_ratio"] > 0.5


def test_sensitive_content_flagged(tmp_path):
    p = tmp_path / "leak.txt"
    p.write_text("Router admin\n\npassword: Sup3rS3cret!\n\nKey AKIAABCDEFGHIJKLMNOP for backups.\n")
    doc = enrich(parse_file(p, "txt"))
    assert set(doc.metadata["sensitive"]["high_risk"]) >= {"password_assignment", "aws_access_key"}


def test_ocr_scanned_pdf(tmp_path):
    """A PDF page that is only an image is detected as scanned and read with local Tesseract."""
    from PIL import Image, ImageDraw
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    img = Image.new("RGB", (1400, 300), "white")
    ImageDraw.Draw(img).text((40, 100), "SSH CONNECTION FAILURE CHECK PORT 22", fill="black", font_size=60)
    img_path = tmp_path / "scan.png"
    img.save(img_path)
    pdf = tmp_path / "scan.pdf"
    c = canvas.Canvas(str(pdf), pagesize=A4)
    c.drawImage(str(img_path), 40, 600, width=520, height=110)
    c.save()
    doc = parse_file(pdf, "pdf", ParseOptions(ocr_enabled=True, ocr_languages="eng"))
    assert doc.metadata["ocr_pages"] == [1]
    assert "PORT 22" in doc.text.upper()


def test_langchain_loader_yields_documents(fixtures_dir):
    docs = list(ExtractedDocumentLoader(fixtures_dir / "kubernetes-troubleshooting.md", "markdown").lazy_load())
    assert docs and docs[0].metadata["block_type"] == "heading"
    assert all("start_index" in d.metadata for d in docs)
