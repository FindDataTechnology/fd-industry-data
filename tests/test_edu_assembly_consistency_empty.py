"""check_consistency 对合法空课程不得误报（回归）。

空课程是受支持结果：build_manifest 在无 items 时置 aggregate.commercial_ok=False
（license.py），而 all([])==True——若不设非空守卫，三方对账会对空课程误报
「聚合 commercial_ok 宽于逐条许可」并 exit 1，违反 check_consistency 的
「退出码：0 一致」契约。
"""
from __future__ import annotations

from edu_assembly.assemble import assemble
from edu_assembly.check_consistency import check
from edu_assembly.package import export
from edu_assembly.retrieve import CatalogView

ROWS = [
    {"resource_id": "m.cc0", "title": "Open Notes", "subject": "calculus",
     "license": "CC0", "license_layer": "cc0_pd", "commercial_ok": True,
     "body_state": "fulltext", "source_url": "https://example.org/cc0",
     "creator": "A. Author", "scraped_at": "2026-11-20T00:00:00+00:00"},
]


class Store:
    def __init__(self, rows=None):
        self._rows = ROWS if rows is None else rows

    def rows(self):
        return list(self._rows)


def test_empty_course_is_consistent(tmp_path):
    # topic 无匹配 → 空课程（gap reason=no_match），三方对账须 exit 0
    res = assemble("astronomy", CatalogView(Store()), target_use="noncommercial")
    assert res["license_manifest"]["items"] == []
    assert res["license_manifest"]["aggregate"]["commercial_ok"] is False
    out = tmp_path / "empty.imscc"
    export(res, out)
    assert check(res["course"], res["license_manifest"], out) == []


def test_nonempty_tampered_aggregate_still_flagged(tmp_path):
    # 守卫不得放宽检测：非空课程聚合被改宽仍要报
    res = assemble("calculus", CatalogView(Store()), target_use="noncommercial")
    out = tmp_path / "course.imscc"
    export(res, out)
    assert check(res["course"], res["license_manifest"], out) == []
    tampered = {"items": [dict(it, commercial_ok=False)
                          for it in res["license_manifest"]["items"]],
                "aggregate": {"commercial_ok": True, "link_only": []}}
    problems = check(res["course"], tampered, out)
    assert any("聚合 commercial_ok 宽于逐条许可" in p for p in problems)


def test_item_id_with_slash_roundtrips(tmp_path):
    """含 "/" 的 item_id（如 DOAB handle 20.500.12854/1）三方对账须一致，不得误判。"""
    rows = [{"resource_id": "edu.book.doab.20.500.12854/1", "title": "DOAB Book",
             "subject": "calculus", "license": "CC BY", "license_layer": "oa_cc_by",
             "commercial_ok": True, "body_state": "link_only",
             "source_url": "https://directory.doabooks.org/handle/20.500.12854/1",
             "creator": "X", "scraped_at": "2026-11-20T00:00:00+00:00"}]
    res = assemble("calculus", CatalogView(Store(rows)), target_use="noncommercial")
    out = tmp_path / "doab.imscc"
    export(res, out)
    assert check(res["course"], res["license_manifest"], out) == []


def test_unreadable_package_exits_2(tmp_path):
    """包不可读/缺失属「判不出」，按 docstring 须 exit 2，不得当成「有差异」exit 1。"""
    from edu_assembly.check_consistency import main
    (tmp_path / "course.json").write_text('{"outline": []}', encoding="utf-8")
    (tmp_path / "license_manifest.json").write_text('{"items": [], "aggregate": {}}', encoding="utf-8")
    # course.imscc 缺失 → ZipFile 打不开
    assert main(["--dir", str(tmp_path)]) == 2
