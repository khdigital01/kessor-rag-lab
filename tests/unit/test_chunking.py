"""Chunking engine: token counting, validation, overlap, headings, tables, tickets, parent-child,
duplicates, statistics. Uses the real BGE-M3 tokenizer."""
from __future__ import annotations

import json

import pytest

from chunking import ChunkingConfig, ChunkingConfigError, run_chunking
from parsers.text_parser import parse_markdown

from .conftest import make_doc

LONG_SECTION = " ".join(f"Sentence {i} explains how to check the SSH daemon and firewall rules on a VPS." for i in range(120))
GUIDE = f"""# VPS Guide

Intro paragraph about ExampleCloud VPS support.

## SSH Connection Failure

{LONG_SECTION}

## Disk Space

Run df -h to check usage. Remove old logs.

### Inodes

Run df -i when inodes are exhausted.

## DNS Resolution

Check /etc/resolv.conf for nameservers.
"""


def test_token_count_is_not_character_count(counter):
    text = "Customer cannot connect to VPS through SSH."
    assert counter.count(text) != len(text)
    assert 5 < counter.count(text) < 20
    km = "មិនអាចភ្ជាប់ទៅ VPS តាម SSH បានទេ"
    assert counter.count(km) > 0 and counter.count(km) != len(km)


@pytest.mark.parametrize("bad, message", [
    ({"chunk_size": 0}, "positive"),
    ({"chunk_size": 100, "chunk_overlap": 100}, "Overlap must be smaller"),
    ({"chunk_size": 9000}, "at most"),
    ({"strategy": "nope"}, "Unknown strategy"),
    ({"chunk_size": 100, "min_chunk_size": 150}, "Minimum chunk size"),
    ({"strategy": "parent_child", "parent_chunk_size": 200, "child_chunk_size": 300}, "Child chunk size"),
])
def test_config_validation(bad, message):
    with pytest.raises(ChunkingConfigError) as err:
        ChunkingConfig.from_dict(bad).validate()
    assert any(message in e for e in err.value.errors)


def test_default_config_values():
    cfg = ChunkingConfig()
    assert (cfg.strategy, cfg.chunk_size, cfg.chunk_overlap) == ("heading_recursive", 500, 80)
    assert cfg.preserve_headings and cfg.include_document_title


def test_heading_recursive_preserves_headings_and_respects_size(counter):
    doc = make_doc(GUIDE)
    res = run_chunking(doc, ChunkingConfig(chunk_size=200, chunk_overlap=30, min_chunk_size=10), counter)
    assert res.chunks
    for c in res.chunks:
        assert c.token_count <= 200, c.token_count
        assert c.content.strip()
        assert doc.text[c.start:c.end].strip() == c.content  # offsets point at the exact source text
    ssh = [c for c in res.chunks if c.heading_path and c.heading_path[-1] == "SSH Connection Failure"]
    assert len(ssh) >= 2, "oversized section must be split recursively"
    # Topics are never mixed: SSH chunks do not contain DNS text.
    assert all("resolv.conf" not in c.content for c in ssh)
    # Subsections of the same topic can be packed together and are recorded.
    disk = [c for c in res.chunks if "Disk Space" in c.heading_path]
    assert disk and "Inodes" in (disk[0].metadata.get("sections") or [])


def test_context_prefix_and_embedding_tokens(counter):
    doc = make_doc(GUIDE)
    res = run_chunking(doc, ChunkingConfig(), counter)
    c = next(c for c in res.chunks if "DNS Resolution" in c.heading_path)
    assert c.context_prefix.startswith("Document: VPS Guide")
    assert "Section: DNS Resolution" in c.context_prefix
    assert c.embed_tokens > c.token_count
    res2 = run_chunking(doc, ChunkingConfig(include_document_title=False, include_section_title=False), counter)
    assert all(x.context_prefix == "" for x in res2.chunks)


def test_recursive_overlap_is_measured_in_tokens(counter):
    doc = make_doc(LONG_SECTION)
    res = run_chunking(doc, ChunkingConfig(strategy="recursive", chunk_size=120, chunk_overlap=40, min_chunk_size=0), counter)
    assert len(res.chunks) > 3
    overlaps = [max(0, a.end - b.start) for a, b in zip(res.chunks, res.chunks[1:])]
    assert any(o > 0 for o in overlaps)
    assert res.stats["overlap_pct"] > 0
    assert res.stats["max_tokens"] <= 120


def test_fixed_token_windows(counter):
    doc = make_doc(LONG_SECTION)
    res = run_chunking(doc, ChunkingConfig(strategy="fixed_token", chunk_size=100, chunk_overlap=20, min_chunk_size=0), counter)
    assert all(c.token_count <= 101 for c in res.chunks)
    assert res.chunks[1].start < res.chunks[0].end  # windows overlap


def test_heading_strategy_one_chunk_per_section(counter):
    doc = make_doc("# T\n\n## A\n\nalpha text\n\n## B\n\nbeta text\n\n## C\n\ngamma text\n")
    res = run_chunking(doc, ChunkingConfig(strategy="heading", chunk_size=300, chunk_overlap=0, min_chunk_size=0), counter)
    assert [c.heading_path[-1] for c in res.chunks] == ["A", "B", "C"]


def test_paragraph_strategy_merges_short_paragraphs(counter):
    paras = "\n\n".join(f"Short paragraph number {i}." for i in range(10))
    doc = make_doc(f"# Notes\n\n{paras}\n")
    res = run_chunking(doc, ChunkingConfig(strategy="paragraph", chunk_size=25, chunk_overlap=0, min_chunk_size=0), counter)
    assert 1 < len(res.chunks) < 10
    assert all(c.token_count <= 25 for c in res.chunks)
    assert all("\n\n" in c.content for c in res.chunks)  # several whole paragraphs per chunk, none split


def test_table_chunks_repeat_headers_and_keep_rows_whole(counter, tmp_path):
    from parsers.base import ParseOptions
    from parsers.csv_parser import CsvParser

    rows = "\n".join(f"svc{i},TCP,{1000 + i},Inbound,note {i}" for i in range(60))
    p = tmp_path / "ports.csv"
    p.write_text("service,protocol,port,direction,notes\n" + rows)
    doc = CsvParser().parse(p, ParseOptions())
    res = run_chunking(doc, ChunkingConfig(strategy="table", chunk_size=120, chunk_overlap=0, min_chunk_size=0), counter)
    assert len(res.chunks) > 2
    seen_rows = []
    for c in res.chunks:
        assert "| service | protocol | port | direction | notes |" in c.content
        assert c.metadata["row_start"] <= c.metadata["row_end"]
        seen_rows += list(range(c.metadata["row_start"], c.metadata["row_end"] + 1))
    assert seen_rows == list(range(2, 62))  # every source row exactly once, in order


def test_ticket_chunks_keep_short_tickets_whole_and_split_long_ones(counter, tmp_path):
    from parsers.base import ParseOptions
    from parsers.json_parser import JsonParser

    long_steps = [f"Step {i}: check the router configuration and the firewall policy carefully." for i in range(80)]
    data = {"tickets": [
        {"id": "T-1", "subject": "SSH down", "product": "VPS", "problem": "Cannot SSH", "symptoms": "timeout",
         "error_codes": ["ETIMEDOUT"], "resolution": "Opened port 22"},
        {"id": "T-2", "subject": "Network loss", "product": "VPC", "problem": "Packet loss", "error_codes": ["ERR-VPC-1042"],
         "troubleshooting": long_steps, "root_cause": "MTU mismatch", "resolution": "Set MTU 1450"},
    ]}
    p = tmp_path / "tickets.json"
    p.write_text(json.dumps(data))
    doc = JsonParser().parse(p, ParseOptions())
    res = run_chunking(doc, ChunkingConfig(strategy="ticket", chunk_size=200, chunk_overlap=20, min_chunk_size=0), counter)
    t1 = [c for c in res.chunks if c.metadata.get("ticket_id") == "T-1"]
    t2 = [c for c in res.chunks if c.metadata.get("ticket_id") == "T-2"]
    assert len(t1) == 1 and "Resolution: Opened port 22" in t1[0].content
    assert len(t2) > 1
    assert all("ERR-VPC-1042" in c.content for c in t2)  # identifying header repeated in every part
    assert any("Resolution: Set MTU 1450" in c.content for c in t2)


def test_parent_child_relationships(counter):
    doc = make_doc(GUIDE)
    res = run_chunking(doc, ChunkingConfig(strategy="parent_child", parent_chunk_size=600, child_chunk_size=120,
                                           chunk_overlap=20, min_chunk_size=0), counter)
    parents = [i for i, c in enumerate(res.chunks) if c.role == "parent"]
    children = [c for c in res.chunks if c.role == "child"]
    assert parents and children
    for c in children:
        assert c.parent_index in parents
        p = res.chunks[c.parent_index]
        assert p.start <= c.start and c.end <= p.end
        assert c.token_count <= 120
    assert res.stats["parent_chunks"] == len(parents)


def test_duplicate_detection(counter):
    para = "Restart the SSH service with systemctl restart sshd and verify that port 22 is listening on the VPS."
    near = para.replace("verify that", "check that")
    other = "Something completely different about DNS resolvers and the resolv.conf file on Ubuntu servers."
    doc = make_doc(f"{para}\n\n{other}\n\n{para}\n\n{near}\n")
    res = run_chunking(doc, ChunkingConfig(strategy="paragraph", chunk_size=40, chunk_overlap=0, min_chunk_size=0,
                                           near_duplicate_threshold=0.6), counter)
    kinds = sorted(c.duplicate_kind for c in res.chunks if c.duplicate_of is not None)
    assert kinds == ["exact", "near"], [(c.content[:30], c.duplicate_kind) for c in res.chunks]
    assert res.stats["exact_duplicates"] == 1 and res.stats["near_duplicates"] == 1


def test_empty_chunks_rejected_and_stats_consistent(counter):
    doc = make_doc(GUIDE)
    res = run_chunking(doc, ChunkingConfig(), counter)
    assert all(c.content.strip() for c in res.chunks)
    s = res.stats
    assert s["total_chunks"] == len(res.chunks)
    assert s["min_tokens"] <= s["avg_tokens"] <= s["max_tokens"]
    assert s["original_tokens"] == counter.count(doc.text)
    assert 90 <= s["coverage_pct"] <= 100


def test_khmer_document_chunking(counter):
    doc = parse_markdown("# មគ្គុទ្ទេសក៍\n\n## SSH\n\n" + "ពិនិត្យថាច្រក 22 ត្រូវបានបើក។ " * 80 + "\n\n## DNS\n\nពិនិត្យ resolv.conf។\n")
    res = run_chunking(doc, ChunkingConfig(chunk_size=120, chunk_overlap=20, min_chunk_size=0), counter)
    assert len(res.chunks) > 2
    for c in res.chunks:
        assert c.token_count <= 120
        # chunks never start with a dangling combining mark or coeng
        assert c.content[0] not in "ាិីំ្"
