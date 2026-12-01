"""cn-province-consumption → semantic_observations.

Reads the unit's stored crawl payloads (``crawl_items``) and writes one annual
observation per (province, year, caliber). No network here: the spider owns
fetching; this module only normalizes stored rows.

Calibers are kept apart as separate concepts — 城镇居民 and 农村居民 consumption
are not interchangeable, and the legal calculators require the urban one.

Period coverage is 2016–2025 (≤ 23 periods), so the series is declared
``short_window``; it is not presented as a long-run trend anywhere.
"""
from __future__ import annotations

from ._common import (
    dedup_latest,
    ensure_unit_concepts,
    fmt,
    insert_rows,
    num,
    unit_items,
)

SOURCE = "cn-province-consumption"

CONCEPTS = [
    ("consumption.per_capita.urban", "城镇居民人均消费支出",
     "Urban Residents Per Capita Consumption Expenditure",
     "人民生活", "元", "value", "yearly", "province", SOURCE),
    ("consumption.per_capita.rural", "农村居民人均消费支出",
     "Rural Residents Per Capita Consumption Expenditure",
     "人民生活", "元", "value", "yearly", "province", SOURCE),
]

CALIBER_CODE = {
    "urban": "consumption.per_capita.urban",
    "rural": "consumption.per_capita.rural",
}


def _province_entities(cur) -> dict[str, int]:
    cur.execute("SELECT code, id FROM entities WHERE entity_type = 'province'")
    return {code: eid for code, eid in cur.fetchall()}


def extract(cur, notes: list[str]) -> list[tuple]:
    """Return 6-tuple rows for insert_rows: (code, etype, eid, date, gran, value)."""
    items = unit_items(cur, SOURCE)
    latest = dedup_latest(
        items, key=lambda p: (p.get("region_code"), str(p.get("year")), p.get("caliber")))
    entities = _province_entities(cur)

    rows: list[tuple] = []
    missing_regions: set[str] = set()
    for p in latest.values():
        code = CALIBER_CODE.get(p.get("caliber"))
        year = str(p.get("year") or "")
        region = str(p.get("region_code") or "")
        value = num(p.get("value"))
        if not code or not year or not region or value is None:
            continue
        eid = entities.get(region)
        if eid is None:
            missing_regions.add(region)
            continue
        rows.append((code, "province", eid, year, "year", fmt(value)))

    if missing_regions:
        notes.append(
            f"SKIP {len(missing_regions)} 个省份无 province 实体（未猜测）："
            f"{sorted(missing_regions)[:5]}")

    counts: dict[tuple, int] = {}
    for r in rows:
        counts[(r[0], r[2])] = counts.get((r[0], r[2]), 0) + 1
    if counts:
        periods = sorted(counts.values())
        notes.append(
            f"short_window: 每省每口径 {periods[0]}–{periods[-1]} 期（年度 2016–2025），"
            "仅供水平读取，不作趋势结论")
    return rows


def run(cur, notes: list[str]) -> int:
    rows = extract(cur, notes)
    codes = {r[0] for r in rows}
    ids = ensure_unit_concepts(cur, SOURCE, CONCEPTS, codes)
    return insert_rows(cur, SOURCE, ids, rows)
