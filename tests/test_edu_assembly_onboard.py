"""客户自有课程库接入契约测试。"""
from __future__ import annotations

import json

from edu_assembly.onboard import ingest, normalize

BASE = {
    "resource_id": "cust.1", "title": "Customer Lesson", "creator": "School",
    "subject": "math", "license": "CC BY-SA", "license_layer": "oa_cc_by",
    "commercial_ok": True, "body_state": "fulltext",
    "source_url": "https://school.example/lesson", "scraped_at": "2026-11-30T00:00:00+00:00",
}


def test_valid_entry_normalized():
    row, reason = normalize(BASE)
    assert reason is None
    assert row["source"] == "customer-corpus"
    assert row["body_state"] == "fulltext"


def test_missing_provenance_rejected():
    for key in ("source_url", "license", "license_layer", "scraped_at"):
        entry = {k: v for k, v in BASE.items() if k != key}
        row, reason = normalize(entry)
        assert row is None and reason.startswith("missing_")


def test_bad_commercial_flag_rejected():
    row, reason = normalize({**BASE, "commercial_ok": "yes"})
    assert row is None and reason == "commercial_ok_not_bool"


def test_script_url_rejected():
    row, reason = normalize({**BASE, "source_url": "javascript:alert(1)"})
    assert row is None and reason == "unsupported_url_scheme"


def test_fulltext_downgraded_for_non_fulltext_license():
    row, reason = normalize({**BASE, "license_layer": "cc-by-nc", "commercial_ok": False})
    assert reason is None and row["body_state"] == "link_only"


def test_duplicates_reported():
    rows, rejected = ingest([BASE, dict(BASE)])
    assert len(rows) == 1
    assert rejected[0]["reason"] == "duplicate_resource_id"


def test_non_object_reported():
    rows, rejected = ingest(["nope"])
    assert rows == [] and rejected[0]["reason"] == "not_an_object"


def test_jsonl_roundtrip(tmp_path):
    p = tmp_path / "manifest.jsonl"
    p.write_text(json.dumps(BASE) + "\n", encoding="utf-8")
    from edu_assembly.onboard import load
    assert load(p)[0]["resource_id"] == "cust.1"


def test_whitespace_only_required_field_rejected():
    """纯空白的必填字段须 fail-closed，不得当作已填（否则空 resource_id 污染目录）。"""
    for key in ("resource_id", "title", "license", "license_layer", "scraped_at"):
        row, reason = normalize({**BASE, key: "   "})
        assert row is None and reason == f"missing_{key}"
