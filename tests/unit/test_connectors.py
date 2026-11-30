"""Connector interface: fixture source, version tracking inputs, permission mapping, contract stubs."""
from __future__ import annotations

import json

import pytest

from connectors.base import ConnectorItem, ConnectorNotConfigured, map_permissions
from connectors.implementations import FixtureConnector, build_connector


def test_fixture_connector_full_and_incremental(tmp_path):
    src = tmp_path / "articles"
    src.mkdir()
    (src / "a.md").write_text("# A\n\nalpha")
    (src / "a.md.meta.json").write_text(json.dumps({"title": "Alpha", "permissions": {"visibility": "staff"}}))
    (src / "b.txt").write_text("beta")
    (src / "ignore.exe").write_bytes(b"MZ")
    c = FixtureConnector({"path": "articles"}, root=str(tmp_path))
    full = c.sync("full", {})
    items = list(full.items)
    assert [i.external_id for i in items] == ["a.md", "b.txt"]  # sidecars and unsupported files skipped
    assert items[0].title == "Alpha" and items[0].source_permissions == {"visibility": "staff"}
    assert full.complete_listing and len(items[0].checksum) == 64
    inc = c.sync("incremental", full.next_cursor)
    assert list(inc.items) == [] and not inc.complete_listing


def test_fixture_connector_rejects_path_escape(tmp_path):
    with pytest.raises(Exception):
        FixtureConnector({"path": "../../etc"}, root=str(tmp_path)).validate_config()


def test_permission_mapping_never_defaults_to_public():
    item = ConnectorItem(external_id="x", title="x", filename="x.md", content=b"x",
                         source_permissions={"visibility": "unknown-value", "groups": ["noc", "other"]})
    mapping = {"classification_field": "visibility", "classification_map": {"public": "public", "staff": "internal"},
               "acl_roles_field": "groups", "role_map": {"noc": "noc_engineer"}}
    d = map_permissions(item, mapping, "internal")
    assert d.classification == "internal" and d.acl_role_keys == ["noc_engineer"]


@pytest.mark.parametrize("ctype", ["external_kb", "ticket_system", "database"])
def test_external_connectors_require_contract(ctype):
    with pytest.raises(ConnectorNotConfigured):
        build_connector(ctype, {}).validate_config()
