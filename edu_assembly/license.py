"""课程级许可：单条判定（闸）与聚合清单。

判定一律 fail-closed：商用目标丢 NC 与未知；任何目标都丢缺许可/缺溯源的条目。
"""
from __future__ import annotations

import re
from typing import Iterable

#: license_layer 属于「全文可落」的集合；其余按仅外链处理。
FULLTEXT_LAYERS = {"cc0", "cc0_pd", "cc-by", "oa_cc_by", "public-domain", "pd"}


def license_layer(row: dict) -> str:
    return str(row.get("license_layer") or row.get("license") or "").strip()


def commercial_ok(row: dict) -> bool | None:
    """True/False/None（None=不可判定）。"""
    v = row.get("commercial_ok")
    return v if isinstance(v, bool) else None


def delivery(row: dict) -> str:
    layer = license_layer(row).lower()
    body = str(row.get("body_state") or "").lower()
    return "fulltext" if body == "fulltext" and layer in FULLTEXT_LAYERS else "link_only"


def attribution(row: dict) -> str:
    title = row.get("title") or row.get("resource_id") or "untitled"
    # 目录行（DOAB/OER）以 creators(list)/authors 携带作者，可能没有单数 creator——须取到作者，
    # 否则「署名随包」的许可清单里作者被塌成 source/unknown。
    creator = (row.get("creator") or row.get("creators") or row.get("authors")
               or row.get("education_source") or row.get("source") or "unknown")
    if not isinstance(creator, str):
        creator = ", ".join(str(c) for c in creator)
    lic = row.get("license") or license_layer(row) or "unknown"
    return f"{title} — {creator} ({lic})"


def gate(row: dict, target_use: str) -> str | None:
    """None = 放行；否则返回拦截原因（写入组装报告）。"""
    if not row.get("source_url"):
        return "missing_source_url"
    if not row.get("scraped_at"):
        return "missing_as_of"
    if not license_layer(row):
        return "unknown_license"
    # 商用目标按许可层拦 NC，不以 commercial_ok 布尔为准：
    # onboard/批量导入可能把 commercial_ok 标 true 而层仍是 CC-BY-NC（spec 以层为准）。
    if target_use == "commercial" and "nc" in re.split(r"[-_ ]", license_layer(row).lower()):
        return "noncommercial_license"
    ok = commercial_ok(row)
    if ok is None:
        return "unknown_license"
    if target_use == "commercial" and not ok:
        return "noncommercial_license"
    return None


def build_manifest(course_id: str, items: Iterable[dict]) -> dict:
    """items 为课程产物里的 item 字典（含 citation/delivery）。"""
    listed = []
    seen = set()
    for item in items:
        iid = item["item_id"]
        if iid in seen:
            continue
        seen.add(iid)
        c = item["citation"]
        listed.append({
            "item_id": iid,
            "license_layer": c["license_layer"],
            "commercial_ok": c["commercial_ok"],
            "attribution": c["attribution"],
        })
    listed.sort(key=lambda x: x["item_id"])
    link_only = sorted(it["item_id"] for it in items if it["delivery"] == "link_only")
    return {
        "schema": "education-license-manifest/v1",
        "course_id": course_id,
        "items": listed,
        "aggregate": {
            "commercial_ok": all(x["commercial_ok"] for x in listed) if listed else False,
            "required_attributions": sorted({x["attribution"] for x in listed}),
            "link_only": sorted(set(link_only)),
        },
    }
