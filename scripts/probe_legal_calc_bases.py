#!/usr/bin/env python3
"""四态探针：法定计算基座（消费支出/省级工资）是否可被取数面消费。

判据取库内真实行（registry verified + semantic_observations），不是仓内自述：
  0 OK           基座登记 verified 且已知省/年有值，负例年份无行
  1 RED          任一断言失败（值缺失/不一致/未登记/负例返回了行）
  2 UNKNOWN      连不上库或查询失败（判不出）
  3 NOT_APPLICABLE 概念/实体不在库（结构性不适用，不应出现在已交付基座上）

由 fd-infra-deploy 的 `legal-calc-base-probe` CronJob 每日调用。
"""
from __future__ import annotations

import json
import os
import sys

DSN_ENV = "FD_OPEN_DATA_MCP_DATABASE_URL"
PROVINCE_CODE = "440000000000"   # 广东
YEAR = "2024"
EXPECTED = {"concept": "consumption.per_capita.urban", "value": 41055.0}
NEGATIVE_YEAR = "2010"


def parse_dsn(raw: str) -> str:
    import re
    return re.sub(r"^(postgres(?:ql)?)\+[a-z0-9_]+://", r"\1://", (raw or "").strip())


def main() -> int:
    dsn = parse_dsn(os.environ.get(DSN_ENV, ""))
    if not dsn:
        print(json.dumps({"state": "UNKNOWN", "reason": f"{DSN_ENV} unset"}, ensure_ascii=False))
        return 2
    try:
        import psycopg2
        conn = psycopg2.connect(dsn)
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"state": "UNKNOWN", "reason": f"connect failed: {type(e).__name__}"}, ensure_ascii=False))
        return 2

    problems = []
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM entities WHERE entity_type='province' AND code=%s",
                (PROVINCE_CODE,),
            )
            row = cur.fetchone()
            if not row:
                print(json.dumps({"state": "NOT_APPLICABLE", "reason": "province entity missing"}, ensure_ascii=False))
                return 3
            entity_id = row[0]

            cur.execute(
                "SELECT count(*) FROM registry_entries"
                " WHERE source_db='fd_open_data' AND semantic_code=%s AND verified=true",
                (EXPECTED["concept"],),
            )
            if cur.fetchone()[0] != 1:
                problems.append("registry entry missing/not verified")

            cur.execute(
                "SELECT o.value, o.unit FROM semantic_observations o"
                " JOIN concepts c ON c.id=o.concept_id"
                " WHERE c.code=%s AND o.entity_type='province' AND o.entity_id=%s AND o.date=%s",
                (EXPECTED["concept"], entity_id, YEAR),
            )
            got = cur.fetchone()
            if not got:
                problems.append(f"missing observation {YEAR}")
            else:
                value, unit = got
                if abs(float(value) - EXPECTED["value"]) > 0.01:
                    problems.append(f"value {value} != {EXPECTED['value']}")
                if unit != "元":
                    problems.append(f"unit {unit!r} != '元'")

            cur.execute(
                "SELECT count(*) FROM semantic_observations o"
                " JOIN concepts c ON c.id=o.concept_id"
                " WHERE c.code=%s AND o.entity_type='province' AND o.entity_id=%s AND o.date=%s",
                (EXPECTED["concept"], entity_id, NEGATIVE_YEAR),
            )
            if cur.fetchone()[0] != 0:
                problems.append(f"negative year {NEGATIVE_YEAR} returned rows")

            cur.execute(
                "SELECT count(*) FROM registry_entries WHERE source_db='nbs'"
                " AND semantic_code='wage.average.urban_unit' AND verified=true",
            )
            if cur.fetchone()[0] < 1:
                problems.append("wage registry entry missing")
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"state": "UNKNOWN", "reason": f"query failed: {type(e).__name__}: {e}"}, ensure_ascii=False))
        return 2
    finally:
        conn.close()

    if problems:
        print(json.dumps({"state": "RED", "problems": problems}, ensure_ascii=False))
        return 1
    print(json.dumps({
        "state": "OK",
        "concept": EXPECTED["concept"], "province": "广东", "year": YEAR,
        "value": EXPECTED["value"], "unit": "元", "negative_year": NEGATIVE_YEAR,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
