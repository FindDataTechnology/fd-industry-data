#!/usr/bin/env python3
"""Register legal calculation bases into the unified indicator registry.

Only registers concepts whose observations are already present — registration
never invents data. Default is dry-run; ``--apply`` writes.

Bases handled here:
  * consumption.per_capita.urban / .rural — sourced from cn-province-consumption
    (31 provinces, annual 2016–2025). Stored in ``semantic_observations`` under
    source_db ``fd_open_data``.

Provincial average wage (``wage.average.urban_unit`` / ``wage.average.urban_on_post``)
is already ingested and registered under source_db ``nbs``; this script verifies
it instead of duplicating it.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

import psycopg2

CONCEPTS = [
    {
        "code": "consumption.per_capita.urban",
        "name_zh": "城镇居民人均消费支出",
        "name_en": "Urban Residents Per Capita Consumption Expenditure",
        "unit": "元",
        "frequency": "yearly",
        "domain": "人民生活",
        "source": "cn-province-consumption",
    },
    {
        "code": "consumption.per_capita.rural",
        "name_zh": "农村居民人均消费支出",
        "name_en": "Rural Residents Per Capita Consumption Expenditure",
        "unit": "元",
        "frequency": "yearly",
        "domain": "人民生活",
        "source": "cn-province-consumption",
    },
]

WAGE_CODES = ("wage.average.urban_unit", "wage.average.urban_on_post")


def _dsn(raw: str) -> str:
    import re
    return re.sub(r"^(postgres(?:ql)?)\+[a-z0-9_]+://", r"\1://", (raw or "").strip())


def verify_wage(cur) -> list[str]:
    cur.execute(
        "SELECT semantic_code FROM registry_entries"
        " WHERE source_db = 'nbs' AND verified = true AND semantic_code = ANY(%s)",
        (list(WAGE_CODES),))
    return [r[0] for r in cur.fetchall()]


def upsert(cur, c: dict) -> None:
    prov = {
        "source": c["source"],
        "reason": "legal calculation base (province-level, annual)",
        "registered_by": "fill-legal-calc-bases",
        "registered_at": datetime.now(timezone.utc).isoformat(),
    }
    cur.execute(
        """
        INSERT INTO registry_entries
            (source_db, source_table, source_column, native_code, semantic_code,
             name_zh, name_en, unit, frequency, domain, provenance, verified,
             verified_at, verified_by)
        VALUES ('fd_open_data', 'concepts', 'code', %s, %s, %s, %s, %s, %s, %s,
                %s, true, now(), 'fill-legal-calc-bases')
        ON CONFLICT ON CONSTRAINT uq_registry_anchor DO UPDATE SET
            semantic_code = EXCLUDED.semantic_code,
            name_zh = EXCLUDED.name_zh,
            name_en = EXCLUDED.name_en,
            unit = EXCLUDED.unit,
            frequency = EXCLUDED.frequency,
            domain = EXCLUDED.domain,
            provenance = EXCLUDED.provenance,
            verified = true,
            verified_at = now(),
            verified_by = 'fill-legal-calc-bases',
            updated_at = now()
        """,
        (c["code"], c["code"], c["name_zh"], c["name_en"], c["unit"],
         c["frequency"], c["domain"], json.dumps(prov, ensure_ascii=False)),
    )
    cur.execute(
        "UPDATE concepts SET verified = true, name_zh = %s, name_en = %s,"
        " unit = %s, frequency = %s"
        " WHERE code = %s AND deprecated = false",
        (c["name_zh"], c["name_en"], c["unit"], c["frequency"], c["code"]),
    )
    if cur.rowcount != 1:
        raise RuntimeError(f"concept {c['code']} not found or duplicated")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dsn", default=os.environ.get("FD_OPEN_DATA_MCP_DATABASE_URL"))
    args = ap.parse_args()
    if not args.dsn:
        raise SystemExit("DSN missing — pass --dsn or set FD_OPEN_DATA_MCP_DATABASE_URL")

    conn = psycopg2.connect(_dsn(args.dsn))
    try:
        with conn.cursor() as cur:
            wage = verify_wage(cur)
            print(f"wage registry verified: {sorted(wage)}")
            if set(wage) != set(WAGE_CODES):
                print("WARN: wage registry entries incomplete; wage base not claimed",
                      file=sys.stderr)
            for c in CONCEPTS:
                cur.execute(
                    "SELECT count(*) FROM semantic_observations o JOIN concepts c"
                    " ON c.id = o.concept_id WHERE c.code = %s", (c["code"],))
                n = cur.fetchone()[0]
                print(f"{c['code']}: observations={n}")
                if n == 0:
                    print(f"SKIP {c['code']}: no observations yet", file=sys.stderr)
                    continue
                if args.apply:
                    upsert(cur, c)
                    print(f"  registered {c['code']}")
        if args.apply:
            conn.commit()
            print("committed")
        else:
            conn.rollback()
            print("dry-run (rollback)")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
