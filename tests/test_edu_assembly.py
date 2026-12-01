"""edu_assembly 产物模型与目录适配的契约测试（2.1–2.3）。"""
from __future__ import annotations

import pytest

from edu_assembly.model import course_id, normalize_input
from edu_assembly.retrieve import CatalogView
from edu_assembly.schema import SchemaError, validate_course, validate_license_manifest

ROWS = [
    {"resource_id": "edu.course.ocw.calc", "title": "Calculus Revisited",
     "description": "single variable", "subject": "mathematics",
     "license": "CC BY-NC-SA", "license_layer": "cc-by-nc", "commercial_ok": False,
     "source_url": "https://ocw.mit.edu/calc", "scraped_at": "2026-11-01T00:00:00+00:00"},
    {"resource_id": "edu.book.pd.calc", "title": "Calculus Made Easy",
     "subject": "mathematics", "license": "PD", "license_layer": "cc0_pd",
     "commercial_ok": True, "source_url": "https://gutenberg.org/1",
     "scraped_at": "2026-11-02T00:00:00+00:00"},
    {"resource_id": "edu.broken.no-license", "title": "No license row",
     "source_url": "https://example.invalid/x", "scraped_at": "2026-11-03T00:00:00+00:00"},
]


class SpyStore:
    def __init__(self, rows):
        self._rows = rows
        self.calls = 0

    def rows(self):
        self.calls += 1
        return list(self._rows)


def _course(item_ids=("edu.course.ocw.calc",)):
    return {
        "schema": "education-course/v1",
        "course_id": course_id("calculus", item_ids),
        "title": "Calculus",
        "target_use": "noncommercial",
        "catalog_snapshot": {"as_of": "2026-11-30", "item_ids": list(item_ids)},
        "outline": [{
            "section_id": "s1", "title": "Limits",
            "items": [{
                "item_id": "edu.course.ocw.calc", "role": "material", "delivery": "link_only",
                "citation": {"source_url": "https://ocw.mit.edu/calc", "license_layer": "cc-by-nc",
                             "commercial_ok": False, "attribution": "MIT OCW, CC BY-NC-SA",
                             "as_of": "2026-11-01T00:00:00+00:00"},
            }],
        }],
        "gaps": [],
    }


def test_valid_course_passes():
    validate_course(_course())


def test_missing_field_rejected_with_path():
    doc = _course()
    del doc["outline"]
    with pytest.raises(SchemaError) as e:
        validate_course(doc)
    assert "outline" in str(e.value)


def test_missing_citation_field_rejected():
    doc = _course()
    del doc["outline"][0]["items"][0]["citation"]["as_of"]
    with pytest.raises(SchemaError) as e:
        validate_course(doc)
    assert "citation" in str(e.value) and "as_of" in str(e.value)


def test_license_manifest_shape():
    doc = {
        "schema": "education-license-manifest/v1", "course_id": "course-x",
        "items": [{"item_id": "a", "license_layer": "cc0_pd", "commercial_ok": True,
                   "attribution": "PD"}],
        "aggregate": {"commercial_ok": True, "required_attributions": [], "link_only": []},
    }
    validate_license_manifest(doc)
    doc["aggregate"]["commercial_ok"] = "yes"
    with pytest.raises(SchemaError):
        validate_license_manifest(doc)


def test_course_id_is_snapshot_bound():
    assert course_id("Calculus", ["a", "b"]) == course_id("  calculus ", ["b", "a"])
    assert course_id("Calculus", ["a", "b"]) != course_id("Calculus", ["a", "b", "c"])
    assert normalize_input("  A  b ") == "a b"


def test_catalog_view_reads_through_store_and_drops_unpublished():
    store = SpyStore(ROWS)
    view = CatalogView(store)
    assert store.calls == 0, "构造期不得预读"
    assert view.published_ids() == ["edu.book.pd.calc", "edu.course.ocw.calc"]
    assert store.calls == 1
    # 缺许可层的行不是已发布条目，候选集里不得出现
    assert view.get("edu.broken.no-license") is None
    assert view.get("edu.course.ocw.calc")["commercial_ok"] is False
    assert [r["resource_id"] for r in view.search(["calculus"])] == [
        "edu.book.pd.calc", "edu.course.ocw.calc"]


def test_catalog_view_search_indexes_creators_list():
    """retrieve docstring 承诺按「创作者」匹配；DOAB/OER 行以 creators/authors 携带作者。"""
    rows = [dict(ROWS[1], resource_id="edu.book.kant",
                 title="Critique of Pure Reason", creator=None,
                 creators=["Kant, Immanuel"])]
    view = CatalogView(SpyStore(rows))
    assert [r["resource_id"] for r in view.search(["Kant, Immanuel"])] == ["edu.book.kant"]
