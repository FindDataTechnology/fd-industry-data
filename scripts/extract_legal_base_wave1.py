#!/usr/bin/env python3
"""Legal-base wave — run every extractor under scripts/legal_base_extractors/.

One extractor module per source unit; each exposes ``SOURCE``, ``CONCEPTS`` and
``extract(cur, notes)``. The shared write discipline lives in
``scripts/restaurant_extractors/_common.py`` (re-exported by this package).

Usage:

    python3 scripts/extract_legal_base_wave1.py --dsn "$DSN" --dry-run
    python3 scripts/extract_legal_base_wave1.py --dsn "$DSN"
    python3 scripts/extract_legal_base_wave1.py --dsn "$DSN" --only cn-province-consumption
"""
from __future__ import annotations

import argparse
import importlib
import os
import pkgutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import psycopg2

sys.path.insert(0, str(Path(__file__).resolve().parent))

from legal_base_extractors._common import ensure_unit_concepts, insert_rows  # noqa: E402

PACKAGE = "legal_base_extractors"


def load_extractors() -> dict:
    pkg = importlib.import_module(PACKAGE)
    found = {}
    for info in pkgutil.iter_modules(pkg.__path__):
        if info.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{PACKAGE}.{info.name}")
        if hasattr(mod, "SOURCE") and hasattr(mod, "extract"):
            found[mod.SOURCE] = mod
    return found


def _dsn(raw: str) -> str:
    import re
    return re.sub(r"^(postgres(?:ql)?)\+[a-z0-9_]+://", r"\1://", (raw or "").strip())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("FD_OPEN_DATA_MCP_DATABASE_URL"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default=None)
    args = ap.parse_args()
    if not args.dsn:
        raise SystemExit("DSN missing — pass --dsn or set FD_OPEN_DATA_MCP_DATABASE_URL")

    extractors = load_extractors()
    wanted = set(args.only.split(",")) if args.only else None
    if wanted:
        unknown = wanted - set(extractors)
        if unknown:
            raise SystemExit(f"unknown sources: {sorted(unknown)}; available: {sorted(extractors)}")

    started_at = datetime.now(timezone.utc)
    conn = psycopg2.connect(_dsn(args.dsn))
    try:
        conn.autocommit = False
        with conn.cursor() as cur:
            for source, mod in extractors.items():
                if wanted and source not in wanted:
                    continue
                notes: list[str] = []
                cur.execute("SAVEPOINT unit")
                try:
                    rows = mod.extract(cur, notes)
                    codes = {r[0] for r in rows}
                    ids = ensure_unit_concepts(cur, source, mod.CONCEPTS, codes)
                    if args.dry_run:
                        cur.execute("ROLLBACK TO SAVEPOINT unit")
                        inserted = 0
                    else:
                        inserted = insert_rows(cur, source, ids, rows)
                        cur.execute("RELEASE SAVEPOINT unit")
                    print(f"{source}: rows={len(rows)} inserted={inserted}")
                    for n in notes:
                        print(f"  note: {n}")
                except Exception as e:  # noqa: BLE001
                    cur.execute("ROLLBACK TO SAVEPOINT unit")
                    print(f"{source}: FAILED {type(e).__name__}: {e}", file=sys.stderr)
                    raise
        conn.rollback() if args.dry_run else conn.commit()
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
