"""OpenMAIC 课堂桥接契约测试（素材包 + 生成请求）。"""
from __future__ import annotations

import json

from edu_assembly import openmaic
from edu_assembly.assemble import assemble
from edu_assembly.retrieve import CatalogView

ROWS = [
    {"resource_id": "m.cc0", "title": "Open Notes", "subject": "calculus",
     "license": "CC0", "license_layer": "cc0_pd", "commercial_ok": True,
     "body_state": "fulltext", "source_url": "https://example.org/cc0",
     "creator": "A. Author", "scraped_at": "2026-11-20T00:00:00+00:00"},
    {"resource_id": "m.card", "title": "Platform Course", "subject": "calculus",
     "license": "proprietary", "license_layer": "metadata_only", "commercial_ok": True,
     "body_state": "link_only", "source_url": "https://platform.example/course",
     "creator": "Platform", "scraped_at": "2026-11-22T00:00:00+00:00"},
]


class Store:
    def rows(self):
        return list(ROWS)


def _result():
    return assemble("calculus", CatalogView(Store()), target_use="noncommercial")


def test_material_carries_license_and_links_only(tmp_path):
    bundle = openmaic.export_bundle(_result(), tmp_path)
    text = open(bundle["material"], encoding="utf-8").read()
    assert "A. Author" in text and "https://example.org/cc0" in text
    assert "cc0_pd" in text and "仅外链" in text
    assert "metadata_only" in text
    # 卡层没有正文：只有标题/外链/元数据
    assert "Platform Course" in text and "platform.example" in text
    assert "正文摘录" not in text


def test_requirement_asks_for_citations_and_nc_warning(tmp_path):
    bundle = openmaic.export_bundle(_result(), tmp_path)
    req = bundle["requirement"]
    assert "来源" in req and "许可" in req and "不得扩写" in req
    assert "禁商用" in req or "NC" in req


def test_request_has_only_contract_fields(tmp_path):
    bundle = openmaic.export_bundle(_result(), tmp_path)
    assert set(bundle["request"]) == {"requirement"}


def test_submit_uploads_then_posts_contract_fields(tmp_path, monkeypatch):
    bundle = openmaic.export_bundle(_result(), tmp_path)
    calls = []

    def fake_post(url, body, headers):
        calls.append((url, body, headers))
        if url.endswith("/api/materials"):
            return {"material": {"id": "mat-1"}}
        return {"jobId": "run-1", "status": "queued"}

    monkeypatch.setattr(openmaic, "_post", fake_post)
    out = openmaic.submit("https://maic.example", tmp_path / openmaic.MATERIAL_NAME,
                          bundle["requirement"], poll=False)
    assert out["jobId"] == "run-1"
    assert calls[0][0].endswith("/api/materials")
    payload = json.loads(calls[1][1])
    assert set(payload) == {"requirement", "materialIds"}
    assert payload["materialIds"] == ["mat-1"]


def test_submit_requires_material_id(tmp_path, monkeypatch):
    bundle = openmaic.export_bundle(_result(), tmp_path)
    monkeypatch.setattr(openmaic, "_post", lambda *a, **k: {"ok": True})
    try:
        openmaic.submit("https://maic.example", tmp_path / openmaic.MATERIAL_NAME,
                        bundle["requirement"], poll=False)
    except RuntimeError as e:
        assert "no id" in str(e)
    else:
        raise AssertionError("missing material id must fail loud")


def test_classroom_material_accepts_assembled_course_artifact():
    from edu_classroom_mcp import server
    out = server.classroom_material(_result())
    assert "A. Author" in out["material_markdown"]
    assert "calculus" in out["requirement"]
