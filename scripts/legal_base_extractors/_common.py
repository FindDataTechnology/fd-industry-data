"""Shim: legal-base extractors reuse the audited write helpers.

The single implementation lives in ``scripts/restaurant_extractors/_common.py``
(additive insert, obs_month bucket, latest-scraped dedup, trend gate). This
package only re-exports it under a legal-base import path so the shared
discipline cannot drift between copies.
"""
from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = str(Path(__file__).resolve().parents[1])
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from restaurant_extractors._common import (  # noqa: E402
    dedup_latest,
    ensure_unit_concepts,
    fmt,
    gate_periods,
    insert_rows,
    num,
    obs_month_of,
    unit_items,
)

__all__ = [
    "dedup_latest",
    "ensure_unit_concepts",
    "fmt",
    "gate_periods",
    "insert_rows",
    "num",
    "obs_month_of",
    "unit_items",
]
