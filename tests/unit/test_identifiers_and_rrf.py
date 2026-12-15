"""Exact identifier extraction (keyword search) and Reciprocal Rank Fusion details."""
from __future__ import annotations

import math

from retrieval.rrf import fuse, reciprocal_rank_fusion
from shared.identifiers import extract_identifiers, index_values, query_identifiers


def kinds(text: str) -> dict[str, str]:
    return {i.value: i.kind for i in extract_identifiers(text)}


def test_cve_ghsa_cwe_ids():
    found = kinds("log4j-core is affected by cve-2021-44228 (GHSA-jfh8-c2jp-5v3q, CWE-502).")
    assert found["CVE-2021-44228"] == "cve"
    assert found["GHSA-JFH8-C2JP-5V3Q"] == "ghsa"
    assert found["CWE-502"] == "cwe"


def test_ip_addresses_are_exact_and_validated():
    found = kinds("Allow 10.0.0.1 and 10.0.0.10, subnet 10.20.1.0/24, IPv6 2001:db8::10, not 999.1.1.1 or 10:30:00")
    assert found["10.0.0.1"] == "ipv4" and found["10.0.0.10"] == "ipv4" and found["10.20.1.0/24"] == "ipv4"
    assert found["2001:db8::10"] == "ipv6"
    assert found.get("999.1.1.1") != "ipv4"  # invalid octet: never an IP (it may still look like a version)
    assert "10:30:00" not in found
    # the CIDR network address is also stored, so a query for the address finds the chunk
    assert "10.20.1.0" in index_values("subnet 10.20.1.0/24")


def test_hashes_versions_and_packages():
    sha = "3f786850e387550fdab836ed7e6dc881de23001b4f0b3a1c5d4e3f7a9b0c1d2e"
    found = kinds(f"sha256 {sha}; md5 9e107d9d372bb6826bd81d3542a419d6; MySQL 8.0.36; openssl==1.0.1f; "
                  "pkg:maven/org.apache.logging.log4j/log4j-core@2.14.1")
    assert found[sha] == "sha256"
    assert found["9e107d9d372bb6826bd81d3542a419d6"] == "md5"
    assert found["8.0.36"] == "version"
    assert found["openssl@1.0.1f"] == "package"
    assert found["pkg:maven/org.apache.logging.log4j/log4j-core@2.14.1"] == "purl"
    stored = index_values("pkg:maven/org.apache.logging.log4j/log4j-core@2.14.1")
    assert {"log4j-core@2.14.1", "2.14.1", "log4j-core"} <= set(stored)


def test_error_codes_and_ports():
    found = kinds("ERROR 2003 (HY000) on port 3306; ECONNREFUSED; ERR_SSL_PROTOCOL_ERROR; ORA-00942; ERR-VPC-1042")
    assert found["ERROR 2003"] == "error_code"
    assert found["port 3306"] == "port"
    assert found["ECONNREFUSED"] == "error_code"
    assert found["ERR_SSL_PROTOCOL_ERROR"] == "error_code"
    assert found["ORA-00942"] == "code" and found["ERR-VPC-1042"] == "code"


def test_domains_exclude_file_names():
    found = kinds("Connect to db01.example.test, not config.json or backup.tar")
    assert found["db01.example.test"] == "domain"
    assert "config.json" not in found and "backup.tar" not in found


def test_plain_text_has_no_identifiers():
    assert extract_identifiers("The server is slow. Ratio 3.5 and section 1.2 of the guide.") == []
    assert extract_identifiers("") == []


def test_query_identifiers_are_not_broadened():
    # A stored chunk with a package also stores the bare version; a query never does.
    assert [i.key for i in query_identifiers("log4j-core@2.14.1")] == ["log4j-core@2.14.1"]


def test_rrf_formula_one_based_ranks_and_missing_lists():
    items = {it.item_id: it for it in fuse({"semantic": ["a", "b"], "keyword": ["b", "c"]}, k=60)}
    assert math.isclose(items["a"].score, 1 / 61)                 # only in the semantic list
    assert math.isclose(items["b"].score, 1 / 62 + 1 / 61)        # rank 2 + rank 1
    assert items["c"].ranks == {"keyword": 2} and "semantic" not in items["c"].contributions
    assert math.isclose(items["c"].contributions["keyword"], 1 / 62)


def test_rrf_deduplicates_and_breaks_ties_deterministically():
    fused = fuse({"semantic": ["x", "x", "y"], "keyword": []}, k=60)
    assert [it.item_id for it in fused] == ["x", "y"]
    assert math.isclose(fused[0].score, 1 / 61)                   # a repeated id is counted once
    # equal scores: best individual rank first, then the id
    tie = fuse({"semantic": ["b", "a"], "keyword": ["a", "b"]}, k=60)
    assert [it.item_id for it in tie] == ["a", "b"]
    assert reciprocal_rank_fusion({"semantic": ["b", "a"], "keyword": ["a", "b"]}) == \
        reciprocal_rank_fusion({"keyword": ["a", "b"], "semantic": ["b", "a"]})
