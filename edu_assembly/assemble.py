"""组装入口：主题/大纲 → 课程产物 + 课程级许可清单 + 组装报告。"""
from __future__ import annotations

from typing import Callable

from . import license as lic
from . import outline as outline_mod
from .model import course_id
from .schema import validate_course, validate_license_manifest


class SearchUnavailable(Exception):
    """目录通道不可达（与「无匹配」严格区分）。"""

    def __init__(self, channel: str, reason: str = "upstream_unreachable"):
        self.channel = channel
        self.reason = reason
        super().__init__(f"{channel}: {reason}")


def _citation(row: dict) -> dict:
    return {
        "source_url": str(row["source_url"]),
        "license_layer": lic.license_layer(row),
        "commercial_ok": bool(lic.commercial_ok(row)),
        "attribution": lic.attribution(row),
        "as_of": str(row.get("scraped_at") or ""),
    }


def assemble(
    topic: str,
    view,
    target_use: str = "noncommercial",
    outline: list[dict] | None = None,
    llm: Callable[[str], str] | None = None,
    per_section: int = 3,
    search: Callable[[list[str], int], list[dict]] | None = None,
) -> dict:
    if target_use not in ("commercial", "noncommercial"):
        raise ValueError("target_use must be commercial|noncommercial")
    search = search or view.search
    sections = outline_mod.build(outline, topic, view, llm)

    used: list[dict] = []
    out_sections: list[dict] = []
    gaps: list[dict] = []
    excluded: list[dict] = []

    for i, section in enumerate(sections):
        terms = section["concepts"] or [section["title"]]
        try:
            rows = search(terms, per_section * 2)
        except SearchUnavailable as e:
            gaps.append({"concept": section["title"], "reason": "channel_failure",
                         "channel": e.channel, "detail": e.reason})
            out_sections.append({"section_id": f"s{i + 1}", "title": section["title"], "items": []})
            continue

        items: list[dict] = []
        for row in rows:
            if len(items) >= per_section:
                break
            iid = str(row.get("resource_id") or "")
            if not iid:
                excluded.append({"item_id": "", "reason": "missing_resource_id"})
                continue
            reason = lic.gate(row, target_use)
            if reason:
                excluded.append({"item_id": iid, "reason": reason})
                continue
            if view.get(iid) is None:
                excluded.append({"item_id": iid, "reason": "not_published"})
                continue
            item = {
                "item_id": iid,
                "role": "material",
                "delivery": lic.delivery(row),
                "citation": _citation(row),
            }
            items.append(item)
            used.append(item)

        if len(items) < per_section:
            gaps.append({"concept": section["title"],
                         "reason": "no_match" if not rows else "insufficient"})
        out_sections.append({"section_id": f"s{i + 1}", "title": section["title"], "items": items})

    snapshot_ids = sorted({it["item_id"] for it in used})
    as_of = max((it["citation"]["as_of"] for it in used), default="")
    cid = course_id(topic, snapshot_ids)
    course = {
        "schema": "education-course/v1",
        "course_id": cid,
        "title": str(topic).strip(),
        "target_use": target_use,
        "catalog_snapshot": {"as_of": as_of, "item_ids": snapshot_ids},
        "outline": out_sections,
        "gaps": gaps,
    }
    manifest = lic.build_manifest(cid, used)
    validate_course(course)
    validate_license_manifest(manifest)
    return {
        "course": course,
        "license_manifest": manifest,
        "report": {
            "course_id": cid,
            "items": len(snapshot_ids),
            "sections": len(out_sections),
            "gaps": gaps,
            "excluded": excluded,
        },
    }
