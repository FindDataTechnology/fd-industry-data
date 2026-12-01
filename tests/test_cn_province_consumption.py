"""cn-province-consumption spider parsing (no network)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SPIDER = REPO / "spiders" / "cn-province-consumption" / "spider.py"


def _load():
    spec = importlib.util.spec_from_file_location("cn_province_consumption", SPIDER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_parses_urban_and_rural_and_skips_empty(monkeypatch):
    mod = _load()
    doc = {
        "success": True,
        "data": [
            {"name": "2024年", "values": [
                {"_id": "6515d6841f0e4344951fff13d4e01b07", "value": "53214", "du_name": "元"},
                {"_id": "a94b600236fe437aaee2872625e5c1d5", "value": "27349", "du_name": "元"},
            ]},
            {"name": "2025年", "values": [
                {"_id": "6515d6841f0e4344951fff13d4e01b07", "value": "", "du_name": "元"},
            ]},
        ],
    }
    monkeypatch.setattr(mod, "PROVINCES", [("北京市", "110000000000")])
    monkeypatch.setattr(mod, "_fetch_province", lambda name, code: doc)
    rows = mod.run_cn_province_consumption(limit=10)
    assert {(r["year"], r["caliber"], r["value"]) for r in rows} == {
        ("2024", "urban", 53214.0),
        ("2024", "rural", 27349.0),
    }
    assert all(r["unit"] == "元" and r["source"] == mod.SOURCE for r in rows)


def test_no_rows_raises_instead_of_silently_empty(monkeypatch):
    mod = _load()
    monkeypatch.setattr(mod, "PROVINCES", [("北京市", "110000000000")])
    monkeypatch.setattr(mod, "_fetch_province", lambda name, code: {"success": True, "data": []})
    try:
        mod.run_cn_province_consumption(limit=10)
    except RuntimeError:
        return
    raise AssertionError("empty upstream must raise, not return []")
