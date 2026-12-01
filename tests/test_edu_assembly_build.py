"""课纲、取料、许可闸与课程级清单的契约测试（3.x–4.x）。"""
from __future__ import annotations

import json

import pytest

from edu_assembly import outline as O
from edu_assembly.assemble import SearchUnavailable, assemble
from edu_assembly.retrieve import CatalogView

ROWS = [
    {"resource_id": "m.cc0", "title": "Open Calculus Notes", "subject": "mathematics",
     "license": "CC0", "license_layer": "cc0_pd", "commercial_ok": True,
     "body_state": "fulltext", "source_url": "https://example.org/cc0",
     "creator": "A. Author", "scraped_at": "2026-11-20T00:00:00+00:00"},
    {"resource_id": "m.nc", "title": "Calculus Course", "subject": "mathematics",
     "license": "CC BY-NC-SA", "license_layer": "cc-by-nc", "commercial_ok": False,
     "body_state": "link_only", "source_url": "https://ocw.mit.edu/calc",
     "creator": "MIT OCW", "scraped_at": "2026-11-21T00:00:00+00:00"},
    {"resource_id": "m.card", "title": "Calculus on a Platform", "subject": "mathematics",
     "license": "proprietary", "license_layer": "metadata_only", "commercial_ok": True,
     "body_state": "link_only", "source_url": "https://platform.example/course",
     "creator": "Platform", "scraped_at": "2026-11-22T00:00:00+00:00"},
    {"resource_id": "m.unknown", "title": "Calculus Mystery", "subject": "mathematics",
     "license": "?", "source_url": "https://example.org/unknown",
     "scraped_at": "2026-11-23T00:00:00+00:00"},
    {"resource_id": "m.nosource", "title": "Calculus No Source", "subject": "mathematics",
     "license": "CC0", "license_layer": "cc0_pd", "commercial_ok": True,
     "scraped_at": "2026-11-24T00:00:00+00:00"},
]


class Store:
    def __init__(self, rows):
        self._rows = rows

    def rows(self):
        return list(self._rows)


def _view(rows=ROWS):
    return CatalogView(Store(rows))


def test_outline_from_catalog_is_structural_only():
    out = O.from_catalog(_view(), "calculus")
    assert out and all(set(s) == {"title", "concepts"} for s in out)
    assert all(isinstance(c, str) for s in out for c in s["concepts"])


def test_outline_from_llm_rejects_non_structural_payload():
    good = lambda p: json.dumps([{"title": "Limits", "concepts": ["limit", "continuity"]}])
    assert O.from_llm(good, "calculus")[0]["title"] == "Limits"
    bad = lambda p: json.dumps([{"title": "Limits", "concepts": ["x"], "body": "full text"}])
    with pytest.raises(ValueError):
        O.from_llm(bad, "calculus")


def test_items_come_from_published_snapshot_only():
    res = assemble("calculus", _view(), target_use="noncommercial")
    ids = [it["item_id"] for s in res["course"]["outline"] for it in s["items"]]
    assert ids and set(ids) <= set(_view().published_ids())
    assert "m.unknown" not in ids and "m.nosource" not in ids
    reasons = {e["item_id"]: e["reason"] for e in res["report"]["excluded"]}
    assert reasons.get("m.unknown") == "unknown_license"
    assert reasons.get("m.nosource") == "missing_source_url"


def test_commercial_gate_drops_nc():
    res = assemble("calculus", _view(), target_use="commercial")
    ids = {it["item_id"] for s in res["course"]["outline"] for it in s["items"]}
    assert "m.nc" not in ids
    assert "m.cc0" in ids
    assert res["license_manifest"]["aggregate"]["commercial_ok"] is True
    assert any(e["item_id"] == "m.nc" and e["reason"] == "noncommercial_license"
               for e in res["report"]["excluded"])


def test_aggregate_not_wider_than_items_and_link_only_listed():
    res = assemble("calculus", _view(), target_use="noncommercial")
    man = res["license_manifest"]
    assert man["aggregate"]["commercial_ok"] is False  # 含 NC 条目
    assert "m.card" in man["aggregate"]["link_only"]
    assert all(it["attribution"] for it in man["items"])


def test_citation_carries_five_fields():
    res = assemble("calculus", _view(), target_use="noncommercial")
    for section in res["course"]["outline"]:
        for item in section["items"]:
            assert set(item["citation"]) == {
                "source_url", "license_layer", "commercial_ok", "attribution", "as_of"}
            assert item["citation"]["source_url"]


def test_gap_no_match_when_catalog_empty():
    res = assemble("nonexistent topic", _view([]), target_use="noncommercial")
    assert res["report"]["items"] == 0
    assert res["course"]["gaps"][0]["reason"] == "no_match"


def test_gap_insufficient_when_candidates_all_gated():
    def only_nc(terms, limit):
        return [ROWS[1]]
    res = assemble("calculus", _view(), target_use="commercial", search=only_nc)
    assert res["course"]["gaps"][0]["reason"] == "insufficient"


def test_gap_channel_failure_is_not_no_match():
    def down(terms, limit):
        raise SearchUnavailable("openalex-live", "timeout")
    res = assemble("calculus", _view(), target_use="noncommercial", search=down)
    assert res["course"]["gaps"][0]["reason"] == "channel_failure"
    assert "no_match" not in json.dumps(res["course"]["gaps"])


def test_gap_insufficient_when_fewer_than_per_section():
    # 节拿到 1..per_section-1 项（素材不足）也必须报缺口，不能只报「零项」。
    def one(terms, limit):
        return [ROWS[0]]
    res = assemble("calculus", _view(), target_use="noncommercial",
                   outline=[{"title": "Limits", "concepts": ["calculus"]}],
                   per_section=3, search=one)
    assert len(res["course"]["outline"][0]["items"]) == 1
    assert any(g["reason"] == "insufficient" for g in res["course"]["gaps"])


def test_course_id_stable_and_snapshot_bound():
    a = assemble("calculus", _view(), target_use="noncommercial")["course"]["course_id"]
    b = assemble(" calculus ", _view(), target_use="noncommercial")["course"]["course_id"]
    assert a == b
    fewer = _view([r for r in ROWS if r["resource_id"] != "m.cc0"])
    c = assemble("calculus", fewer, target_use="noncommercial")["course"]["course_id"]
    assert a != c


def test_commercial_gate_drops_nc_even_when_flag_says_ok():
    """商用目标按许可层拦 NC：commercial_ok=true 但层是 CC-BY-NC 仍须拦截（spec 以层为准）。"""
    rows = [{"resource_id": "m.ncflag", "title": "Calculus NC flag", "subject": "mathematics",
             "license": "CC BY-NC", "license_layer": "cc-by-nc", "commercial_ok": True,
             "body_state": "fulltext", "source_url": "https://x/nc", "creator": "X",
             "scraped_at": "2026-11-20T00:00:00+00:00"}]
    res = assemble("calculus", _view(rows), target_use="commercial")
    ids = {it["item_id"] for s in res["course"]["outline"] for it in s["items"]}
    assert "m.ncflag" not in ids
    assert any(e["item_id"] == "m.ncflag" and e["reason"] == "noncommercial_license"
               for e in res["report"]["excluded"])


def test_catalog_row_without_subject_still_yields_items():
    """无 subject 的目录行（onboard 允许、eduspiders 只给 education_source）不应簇进空课。"""
    rows = [dict(ROWS[0], subject=None, source="customer-corpus")]
    res = assemble("calculus", _view(rows), target_use="noncommercial")
    assert [it["item_id"] for s in res["course"]["outline"] for it in s["items"]] == ["m.cc0"]


def test_attribution_uses_catalog_creators_field():
    """目录行以 creators(list)/authors 携带作者（DOAB/OER）；署名须取到作者而非塌成 unknown。"""
    rows = [dict(ROWS[0], resource_id="m.doab", creator=None,
                 creators=["Jane Q. Author"])]
    res = assemble("calculus", _view(rows), target_use="noncommercial")
    assert "Jane Q. Author" in res["license_manifest"]["items"][0]["attribution"]
