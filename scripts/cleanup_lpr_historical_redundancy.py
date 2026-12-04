#!/usr/bin/env python3
"""LPR 1Y 历史「每月多行」清洗：可逆、一次性。

change: fix-lpr-historical-redundancy。

**问题**：`LPR_1Y`（concept 77，entity country/1，lane `akshare`，`granularity='month'`）
在 2013-10..2019-08 每个交易日写一行（每月 5~23 行，值多为同期同一报价），而月频
指标应 1 行/月。LPR_5Y（concept 78）自始至终 1 行/月，无此问题。

**保留规则**（与 change spec 一致）：按 `YYYY-MM` 分组，保留 `date` 最接近 20 号的一行
（当月没有 20 号时取最接近者，等距取更早者），其余删除。只动 `date < '2020-01-01'`
且同月 >1 行的观测；2020 后已正确，不碰。

**注意（实测）**：11 个月在一个月内发生过利率调整（如 2015-06 从 5.05 降到 4.80）。
按 20 号取「当月报价」会把月末那次调整折叠掉，但它会体现在下个月的 as-of 值里
（2015-07 的 20 号值即 4.80），序列不丢信息——这是月频 as-of 口径的正常结果，不是缺陷。

**可逆**：`--apply` 先把将删的全部行（观测 + 关联 `observation_revisions`）写进
`--backup` JSON，再在同一事务内删除；`--rollback` 从该 JSON 原样插回。

用法::

    python3 scripts/cleanup_lpr_historical_redundancy.py --dry-run
    python3 scripts/cleanup_lpr_historical_redundancy.py --apply
    python3 scripts/cleanup_lpr_historical_redundancy.py --rollback
    python3 scripts/cleanup_lpr_historical_redundancy.py --emit-sql   # 只打印删除 SQL

DSN 取 `--dsn` / `FD_OPEN_DATA_DSN` / `FD_OPEN_DATA_MCP_DATABASE_URL`。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys

BATCH_DEFAULT = "lpr-1y-dedup-2026-12-04"
CONCEPT_ID = 77
ENTITY_TYPE, ENTITY_ID = "country", 1
LANE, GRANULARITY = "akshare", "month"
CUTOFF = "2020-01-01"            # 只清洗改革前的日频时代
ANNOUNCE_DAY = 20
BACKUP_DEFAULT = f"/tmp/{BATCH_DEFAULT}.json"

OBS_COLS = ("id", "concept_id", "entity_type", "entity_id", "date", "granularity",
            "value", "unit", "source_used", "fetched_at", "obs_month")
REV_COLS = ("id", "concept_id", "entity_type", "entity_id", "date", "granularity",
            "source_used", "revision_kind", "old_value", "new_value", "batch_id",
            "range_start", "range_end", "point_count", "reason", "revised_at")

_RANKED = f"""
ranked AS (
  SELECT o.id,
         row_number() OVER (
           PARTITION BY substring(o.date, 1, 7)
           ORDER BY abs(extract(day FROM o.date::date) - {ANNOUNCE_DAY}), o.date
         ) AS rn
    FROM semantic_observations o
   WHERE o.concept_id = {CONCEPT_ID}
     AND o.entity_type = '{ENTITY_TYPE}' AND o.entity_id = {ENTITY_ID}
     AND o.granularity = '{GRANULARITY}' AND o.source_used = '{LANE}'
     AND o.date < '{CUTOFF}'
)"""

SELECT_DELETE = f"""
WITH {_RANKED}
SELECT {", ".join("o." + c for c in OBS_COLS)}
  FROM semantic_observations o JOIN ranked r ON r.id = o.id
 WHERE r.rn > 1
 ORDER BY o.date
"""

PLAN = f"""
WITH {_RANKED}
SELECT substring(o.date, 1, 7) AS month, count(*) AS rows_before,
       count(*) FILTER (WHERE r.rn > 1) AS rows_to_delete,
       min(o.date) FILTER (WHERE r.rn = 1) AS keep
  FROM semantic_observations o JOIN ranked r ON r.id = o.id
 GROUP BY 1 HAVING count(*) FILTER (WHERE r.rn > 1) > 0
 ORDER BY 1
"""

DELETE_SQL = f"""
WITH {_RANKED}
DELETE FROM semantic_observations o USING ranked r
 WHERE o.id = r.id AND r.rn > 1
"""


def _dsn(raw: str | None) -> str:
    v = (raw or os.environ.get("FD_OPEN_DATA_DSN")
         or os.environ.get("FD_OPEN_DATA_MCP_DATABASE_URL") or "")
    if not v:
        raise SystemExit("DSN missing — 传 --dsn 或 export FD_OPEN_DATA_DSN")
    return re.sub(r"^(postgres(?:ql)?)\+[a-z0-9_]+://", r"\1://", v.strip())


def _rowdict(cur, row) -> dict:
    return {d.name: (v.isoformat() if isinstance(v, dt.datetime) else v)
            for d, v in zip(cur.description, row)}


def _coord(o: dict) -> tuple:
    return (o["concept_id"], o["entity_type"], o["entity_id"], o["date"],
            o["granularity"], o["source_used"])


def _revisions_for(cur, deleted: list[dict]) -> list[dict]:
    """取与将删观测同坐标的修订行（本库只有 concept 77 的 2 行，全查再筛最简）。"""
    coords = {_coord(o) for o in deleted}
    cur.execute(f"SELECT {', '.join(REV_COLS)} FROM observation_revisions"
                f" WHERE concept_id = {CONCEPT_ID}")
    return [r for r in (_rowdict(cur, row) for row in cur.fetchall())
            if _coord(r) in coords]


def _write_backup(path: str, payload: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def run_apply(cur, backup: str, batch: str) -> dict:
    # 锁住目标概念的现存行，避免与并发抽取互踩
    cur.execute("SELECT id FROM semantic_observations WHERE concept_id=%s FOR UPDATE",
                (CONCEPT_ID,))
    cur.execute(SELECT_DELETE)
    deleted = [_rowdict(cur, r) for r in cur.fetchall()]
    revs = _revisions_for(cur, deleted)
    payload = {"batch_id": batch, "concept_id": CONCEPT_ID,
               "created_at": dt.datetime.now().isoformat(timespec="seconds"),
               "observations": deleted, "revisions": revs}
    _write_backup(backup, payload)          # 先落盘，再删
    if revs:
        cur.execute("DELETE FROM observation_revisions WHERE id = ANY(%s)",
                    ([r["id"] for r in revs],))
    cur.execute("DELETE FROM semantic_observations WHERE id = ANY(%s)",
                ([o["id"] for o in deleted],))
    return {"deleted_observations": len(deleted), "deleted_revisions": len(revs),
            "backup": backup}


def run_rollback(cur, backup: str) -> dict:
    with open(backup, encoding="utf-8") as f:
        payload = json.load(f)
    restored = rev_restored = 0
    for o in payload.get("observations", []):
        cur.execute(
            f"INSERT INTO semantic_observations ({', '.join(OBS_COLS)})"
            f" VALUES ({', '.join(['%s'] * len(OBS_COLS))})"
            " ON CONFLICT ON CONSTRAINT uq_sem_obs DO NOTHING",
            [o[c] for c in OBS_COLS])
        restored += cur.rowcount
    for r in payload.get("revisions", []):
        cur.execute(
            f"INSERT INTO observation_revisions ({', '.join(REV_COLS)})"
            f" VALUES ({', '.join(['%s'] * len(REV_COLS))})"
            " ON CONFLICT (id) DO NOTHING",
            [r[c] for c in REV_COLS])
        rev_restored += cur.rowcount
    return {"restored_observations": restored, "restored_revisions": rev_restored}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dsn", default=None)
    ap.add_argument("--batch", default=BATCH_DEFAULT)
    ap.add_argument("--backup", default=BACKUP_DEFAULT)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--apply", action="store_true")
    g.add_argument("--rollback", action="store_true")
    g.add_argument("--emit-sql", action="store_true")
    args = ap.parse_args(argv)

    if args.emit_sql:
        print(DELETE_SQL)
        return 0

    import psycopg2
    conn = psycopg2.connect(_dsn(args.dsn))
    try:
        with conn.cursor() as cur:
            if args.dry_run:
                cur.execute(PLAN)
                rows = cur.fetchall()
                total = 0
                for m, before, dele, keep in rows:
                    total += dele
                    print(f"  {m}: {before:>2} 行 -> 1（保留 {keep}，删 {dele}）")
                print(f"共 {len(rows)} 个月、将删 {total} 行（dry-run，未写库）")
            elif args.apply:
                print("apply:", run_apply(cur, args.backup, args.batch))
            else:
                print("rollback:", run_rollback(cur, args.backup))
        conn.commit()
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
