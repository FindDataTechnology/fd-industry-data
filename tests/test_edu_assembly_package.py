"""Common Cartridge 导出契约测试（5.1–5.3）。"""
from __future__ import annotations

import json
import zipfile
from xml.etree import ElementTree as ET

import pytest

from edu_assembly.assemble import assemble
from edu_assembly.package import CC_NS, WL_NS, export
from edu_assembly.retrieve import CatalogView
from edu_assembly.schema import SchemaError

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
    def __init__(self, rows=None):
        self._rows = ROWS if rows is None else rows

    def rows(self):
        return list(self._rows)


def _result(rows=None):
    return assemble("calculus", CatalogView(Store(rows)), target_use="noncommercial")


def test_imscc_structure_and_manifest(tmp_path):
    out = tmp_path / "course.imscc"
    report = export(_result(), out)
    assert out.exists() and report["included"]
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
        assert "imsmanifest.xml" in names and "license_manifest.json" in names
        root = ET.fromstring(zf.read("imsmanifest.xml"))
        assert root.tag == f"{{{CC_NS}}}manifest"
        assert root.find(f"{{{CC_NS}}}organizations") is not None
        assert root.find(f"{{{CC_NS}}}resources") is not None
        # 每项都是外链资源，且链接文件存在
        for iid in report["included"]:
            assert f"links/{iid}.xml" in names
            link = ET.fromstring(zf.read(f"links/{iid}.xml"))
            assert link.tag == f"{{{WL_NS}}}webLink"


def test_license_and_attribution_travel_with_package(tmp_path):
    out = tmp_path / "course.imscc"
    export(_result(), out)
    with zipfile.ZipFile(out) as zf:
        man = json.loads(zf.read("license_manifest.json"))
        assert man["aggregate"]["link_only"] == ["m.card"]
        assert all(it["attribution"] for it in man["items"])
        manifest = zf.read("imsmanifest.xml").decode("utf-8")
        assert "Platform" in manifest and "A. Author" in manifest
        # 卡层没有正文/媒体文件
        assert not any(n.startswith("media/") for n in zf.namelist())


def test_unsupported_item_reported_and_not_placed(tmp_path):
    rows = [dict(ROWS[0], resource_id="m.evil", title="Calculus Evil",
                 source_url="javascript:alert(1)")]
    out = tmp_path / "course.imscc"
    report = export(_result(rows), out)
    assert report["unsupported"] == [{"item_id": "m.evil", "reason": "unsupported_url_scheme"}]
    with zipfile.ZipFile(out) as zf:
        assert "links/m.evil.xml" not in zf.namelist()
        assert "m.evil" not in zf.read("imsmanifest.xml").decode("utf-8")


def test_invalid_course_rejected(tmp_path):
    res = _result()
    del res["course"]["outline"]
    with pytest.raises(SchemaError):
        export(res, tmp_path / "broken.imscc")
    assert not (tmp_path / "broken.imscc").exists()


def test_three_way_consistency_and_tamper_detection(tmp_path):
    from edu_assembly.check_consistency import check

    out = tmp_path / "course.imscc"
    res = _result()
    export(res, out)
    assert check(res["course"], res["license_manifest"], out) == []

    tampered = json.loads(json.dumps(res["license_manifest"]))
    tampered["items"] = tampered["items"][:1]
    problems = check(res["course"], tampered, out)
    assert any("许可清单" in p for p in problems)


def test_repeated_item_across_sections_gets_unique_ids(tmp_path):
    """同一素材被多章节引用：manifest 内所有 identifier 必须唯一（CC/IMS 要求）。"""
    from xml.etree import ElementTree as ET
    res = assemble("calculus", CatalogView(Store()), outline=[
        {"title": "Limits", "concepts": ["calculus"]},
        {"title": "Derivatives", "concepts": ["calculus"]},
    ])
    out = tmp_path / "dup.imscc"
    export(res, out)
    with zipfile.ZipFile(out) as zf:
        root = ET.fromstring(zf.read("imsmanifest.xml"))
    ids = [el.get("identifier") for el in root.iter() if el.get("identifier")]
    assert len(ids) == len(set(ids))


def test_url_item_id_package_is_consistent(tmp_path):
    """URL 形态 item_id（OpenAlex 论文）导出后包内链接须与引用一致（_zip_write 不得塌 //）。"""
    from edu_assembly.check_consistency import check

    rows = [{"resource_id": "https://openalex.org/W1", "title": "Calculus Paper",
             "subject": "calculus", "license": "cc0", "license_layer": "cc0_pd",
             "commercial_ok": True, "body_state": "link_only",
             "source_url": "https://openalex.org/W1",
             "scraped_at": "2026-11-20T00:00:00+00:00"}]

    class _S:
        def rows(self):
            return rows

    res = assemble("calculus", CatalogView(_S()), target_use="noncommercial")
    out = tmp_path / "url.imscc"
    export(res, out)
    assert check(res["course"], res["license_manifest"], out) == []
