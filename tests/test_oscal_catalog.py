"""Structural compliance tests for dist/oscal-catalog.json (NIST OSCAL 1.1.2)."""

from __future__ import annotations

import json
import re
import tomllib
import uuid
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
OSCAL_PATH = ROOT / "dist/oscal-catalog.json"
CONTROLS_PATH = ROOT / "data/controls.yaml"
PYPROJECT_PATH = ROOT / "pyproject.toml"

ISO8601_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")
OSCAL_ID_RE = re.compile(r"^[a-z]{3}-\d{2}$")


def _load_catalog() -> dict:
    payload = json.loads(OSCAL_PATH.read_text(encoding="utf-8"))
    assert list(payload.keys()) == ["catalog"], "Top-level OSCAL document must wrap a single 'catalog' object"
    return payload["catalog"]


def test_oscal_catalog_uuid_and_metadata() -> None:
    catalog = _load_catalog()
    pyproject = tomllib.loads(PYPROJECT_PATH.read_text(encoding="utf-8"))
    expected_version = pyproject["project"]["version"]

    # Validate RFC 4122 UUID
    parsed_uuid = uuid.UUID(catalog["uuid"])
    assert str(parsed_uuid) == catalog["uuid"]

    metadata = catalog["metadata"]
    for required_field in ("title", "last-modified", "version", "oscal-version"):
        assert required_field in metadata, f"Missing required OSCAL metadata field: {required_field}"
        assert isinstance(metadata[required_field], str) and metadata[required_field].strip()

    assert metadata["oscal-version"] == "1.1.2"
    assert metadata["version"] == expected_version

    # Validate strict ISO-8601 timestamp with timezone
    last_modified = metadata["last-modified"]
    assert ISO8601_UTC_RE.fullmatch(last_modified), f"Invalid OSCAL last-modified timestamp: {last_modified}"
    parsed_dt = datetime.fromisoformat(last_modified.replace("Z", "+00:00"))
    assert parsed_dt.tzinfo is not None


def test_oscal_catalog_groups_and_all_40_controls() -> None:
    catalog = _load_catalog()
    controls_yaml = yaml.safe_load(CONTROLS_PATH.read_text(encoding="utf-8"))
    expected_domains = controls_yaml["domains"]
    expected_controls = {c["id"].lower(): c for c in controls_yaml["controls"]}

    groups = catalog.get("groups")
    assert isinstance(groups, list) and len(groups) == len(expected_domains) == 10

    seen_group_ids: set[str] = set()
    seen_controls: dict[str, dict] = {}

    for group in groups:
        gid = group["id"]
        assert gid not in seen_group_ids, f"Duplicate group ID: {gid}"
        seen_group_ids.add(gid)
        assert isinstance(group.get("title"), str) and group["title"].strip()
        assert gid.upper() in expected_domains
        assert group["title"] == expected_domains[gid.upper()]

        group_controls = group.get("controls")
        assert isinstance(group_controls, list) and len(group_controls) > 0

        for ctrl in group_controls:
            cid = ctrl["id"]
            assert OSCAL_ID_RE.fullmatch(cid), f"Invalid OSCAL control ID format: {cid}"
            assert cid.startswith(f"{gid}-"), f"Control {cid} placed in wrong group {gid}"
            assert cid not in seen_controls, f"Duplicate control ID: {cid}"
            assert isinstance(ctrl.get("title"), str) and ctrl["title"].strip()

            props = ctrl.get("props", [])
            assert isinstance(props, list) and len(props) > 0
            for prop in props:
                assert isinstance(prop.get("name"), str) and prop["name"].strip()
                assert isinstance(prop.get("value"), str) and prop["value"].strip()

            parts = ctrl.get("parts", [])
            assert isinstance(parts, list) and len(parts) >= 2
            part_names = {p["name"] for p in parts}
            assert {"statement", "assessment-objective"}.issubset(part_names)
            for part in parts:
                assert isinstance(part.get("id"), str) and part["id"].startswith(f"{cid}_")
                assert isinstance(part.get("prose"), str) and part["prose"].strip()

            seen_controls[cid] = ctrl

    assert len(seen_controls) == 40
    assert set(seen_controls.keys()) == set(expected_controls.keys())
    for cid, expected in expected_controls.items():
        assert seen_controls[cid]["title"] == expected["title"]
