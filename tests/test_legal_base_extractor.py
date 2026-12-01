"""legal_base_extractors.cn_province_consumption pure extraction (no DB)."""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

from legal_base_extractors import cn_province_consumption as mod  # noqa: E402


class _Cur:
    def __init__(self, payloads, entities):
        self.payloads = payloads
        self.entities = entities
        self.q = ""

    def execute(self, sql, params=None):
        self.q = sql

    def fetchall(self):
        if "crawl_items" in self.q:
            return [(p,) for p in self.payloads]
        if "entities" in self.q:
            return list(self.entities)
        return []


def test_dedup_keeps_latest_and_maps_entity():
    payloads = [
        {"region_code": "110000000000", "year": "2024", "caliber": "urban",
         "value": 53214, "scraped_at": "2026-12-01"},
        {"region_code": "110000000000", "year": "2024", "caliber": "urban",
         "value": 1, "scraped_at": "2026-11-01"},
        {"region_code": "110000000000", "year": "2024", "caliber": "rural",
         "value": 27349, "scraped_at": "2026-12-01"},
    ]
    notes: list[str] = []
    rows = mod.extract(_Cur(payloads, [("110000000000", 337237)]), notes)
    assert ("consumption.per_capita.urban", "province", 337237, "2024", "year",
            "53214") in rows
    assert ("consumption.per_capita.rural", "province", 337237, "2024", "year",
            "27349") in rows
    assert all(r[5] != "1" for r in rows), "older scraped_at must lose"
    assert any("short_window" in n for n in notes)


def test_unknown_province_is_reported_not_guessed():
    payloads = [
        {"region_code": "999", "year": "2024", "caliber": "urban",
         "value": 1, "scraped_at": "2026-12-01"},
    ]
    notes: list[str] = []
    rows = mod.extract(_Cur(payloads, []), notes)
    assert rows == []
    assert any("SKIP" in n for n in notes)
