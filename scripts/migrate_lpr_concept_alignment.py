#!/usr/bin/env python3
"""LPR 概念对齐：把 `rate.lpr.*` 并入消费者在读的 `LPR_1Y`/`LPR_5Y`，可回滚。

change: enforce-manifest-concept-conformance（tasks 3.3）。

**问题**：`spiders/chinamoney-lpr/manifest.yaml` 声明 `money_market.lpr`，抽取器却写
`rate.lpr.1y/5y`（country/daily）；而宏观看板按 `source_used='akshare'` 读
`LPR_1Y`/`LPR_5Y`（monthly）。结果：看板停在 2026-10-20，更新的 11-20 报价躺在
一个没人读、也没绑定的 code 下。

**本迁移做三件事**（单条数据修改 CTE，原子）：
1. 把 `LPR_1Y`/`LPR_5Y` 的概念身份对齐到 manifest：`measure NULL→'rate'`、
   `source akshare→chinamoney-lpr`（一致性判据 `concepts where source=...` 能看见它们）。
2. 把 `rate.lpr.*` 里 **目标月份尚不存在** 的观测（本次只有 2026-11-20 等 3 个点）
   插入 `LPR_1Y`/`LPR_5Y`，身份 `granularity='month'`、`source_used='akshare'`
   （看板读取键）。每条插入在 `observation_revisions` 留一行，带 `batch_id`。
3. `rate.lpr.1y/5y` 与空壳 `money_market.lpr` 置 `deprecated=true`。

**回滚**：`--rollback` 按 `batch_id` 删除本迁移插入的观测（用修订行里的唯一键定位），
删修订行，恢复概念 `measure=NULL/source='akshare'`，并把三个 code 取消 deprecate。
回滚后若抽取器已按新身份写过同一 (concept,date,month,akshare) 行，会一并删掉——这是
「迁移回滚」的已知边界，回滚前先停 `semantic-extract-daily`。

**执行**：本机持有写权限的连接只能走 DB 宿主 socket，故提供 `--emit-sql`：产出与
`--apply` 完全相同的 SQL，交给 `psql` 执行（一个事务）。集群内有 psycopg2 时可直接
`--apply`。

用法::

    python3 scripts/migrate_lpr_concept_alignment.py --emit-sql > /tmp/lpr.sql
    python3 scripts/migrate_lpr_concept_alignment.py --emit-sql --rollback > /tmp/lpr-undo.sql
    python3 scripts/migrate_lpr_concept_alignment.py --apply        # 需要可写 DSN
    python3 scripts/migrate_lpr_concept_alignment.py --dry-run      # 只报计划
"""
from __future__ import annotations

import argparse
import os
import re
import sys

BATCH_DEFAULT = "conform-lpr-2026-12-04"
LANE = "akshare"                 # 看板 data_plane.series("LPR_1Y", "akshare") 的读取键
SOURCES = ("rate.lpr.1y", "rate.lpr.5y")
TARGETS = ("LPR_1Y", "LPR_5Y")
DEPRECATE = ("rate.lpr.1y", "rate.lpr.5y", "money_market.lpr")
REASON = "enforce-manifest-concept-conformance: merge rate.lpr.* into consumer-read LPR_1Y/5Y"


def _dsn(raw: str) -> str:
    return re.sub(r"^(postgres(?:ql)?)\+[a-z0-9_]+://", r"\1://", (raw or "").strip())


def _safe_batch(batch: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", batch or ""):
        raise SystemExit(f"FATAL: batch_id 只允许字母数字._-：{batch!r}")
    return batch


def _sql_list(values: tuple[str, ...]) -> str:
    return ", ".join("'%s'" % v for v in values)


def apply_sql(batch: str) -> str:
    batch = _safe_batch(batch)
    return f"""
BEGIN;
WITH upd AS (
  UPDATE concepts SET measure='rate', source='chinamoney-lpr'
   WHERE code IN ({_sql_list(TARGETS)})
     AND (measure IS DISTINCT FROM 'rate' OR source IS DISTINCT FROM 'chinamoney-lpr')
   RETURNING 1
), dep AS (
  UPDATE concepts SET deprecated=true
   WHERE code IN ({_sql_list(DEPRECATE)}) AND deprecated IS NOT TRUE
   RETURNING 1
), moved AS (
  INSERT INTO semantic_observations
    (concept_id, entity_type, entity_id, date, granularity, value, unit,
     source_used, fetched_at, obs_month)
  SELECT tgt.id, o.entity_type, o.entity_id, o.date, 'month', o.value, o.unit,
         '{LANE}', now(), NULL
    FROM semantic_observations o
    JOIN concepts src ON src.id = o.concept_id
    JOIN concepts tgt ON tgt.code = CASE src.code
          WHEN 'rate.lpr.1y' THEN 'LPR_1Y'
          WHEN 'rate.lpr.5y' THEN 'LPR_5Y' END
   WHERE src.code IN ({_sql_list(SOURCES)})
     AND o.source_used = 'chinamoney-lpr'
     AND NOT EXISTS (
          SELECT 1 FROM semantic_observations e
           WHERE e.concept_id = tgt.id AND e.entity_type = o.entity_type
             AND e.entity_id = o.entity_id AND e.date = o.date
             AND e.granularity = 'month' AND e.source_used = '{LANE}')
  ON CONFLICT ON CONSTRAINT uq_sem_obs DO NOTHING
  RETURNING concept_id, entity_type, entity_id, date, granularity, value, unit, source_used
), rev AS (
  INSERT INTO observation_revisions
    (concept_id, entity_type, entity_id, date, granularity, source_used,
     revision_kind, old_value, new_value, batch_id, reason, revised_at)
  SELECT m.concept_id, m.entity_type, m.entity_id, m.date, m.granularity, m.source_used,
         'batch',
         CASE m.concept_id WHEN (SELECT id FROM concepts WHERE code='LPR_1Y')
              THEN 'rate.lpr.1y' ELSE 'rate.lpr.5y' END,
         m.value, '{batch}', '{REASON}', now()
    FROM moved m
  RETURNING 1
)
SELECT (SELECT count(*) FROM upd) AS concepts_aligned,
       (SELECT count(*) FROM dep) AS concepts_deprecated,
       (SELECT count(*) FROM moved) AS observations_moved,
       (SELECT count(*) FROM rev) AS revisions_batched;
COMMIT;
"""


def rollback_sql(batch: str) -> str:
    batch = _safe_batch(batch)
    return f"""
BEGIN;
WITH del AS (
  DELETE FROM semantic_observations o
   USING observation_revisions r
   WHERE r.batch_id = '{batch}' AND r.revision_kind = 'batch'
     AND o.concept_id = r.concept_id AND o.entity_type = r.entity_type
     AND o.entity_id = r.entity_id AND o.date = r.date
     AND o.granularity = r.granularity AND o.source_used = r.source_used
   RETURNING 1
), rv AS (
  DELETE FROM observation_revisions WHERE batch_id = '{batch}' RETURNING 1
), restore AS (
  UPDATE concepts SET measure=NULL, source='akshare'
   WHERE code IN ({_sql_list(TARGETS)}) RETURNING 1
), undep AS (
  UPDATE concepts SET deprecated=false
   WHERE code IN ({_sql_list(DEPRECATE)}) RETURNING 1
)
SELECT (SELECT count(*) FROM del) AS observations_deleted,
       (SELECT count(*) FROM rv)  AS revisions_deleted,
       (SELECT count(*) FROM restore) AS concepts_restored,
       (SELECT count(*) FROM undep)   AS concepts_undeprecated;
COMMIT;
"""


def plan_sql() -> str:
    return f"""
SELECT src.code AS source_code, tgt.code AS target_code, o.date, o.value, o.unit
  FROM semantic_observations o
  JOIN concepts src ON src.id = o.concept_id
  JOIN concepts tgt ON tgt.code = CASE src.code
        WHEN 'rate.lpr.1y' THEN 'LPR_1Y'
        WHEN 'rate.lpr.5y' THEN 'LPR_5Y' END
 WHERE src.code IN ({_sql_list(SOURCES)}) AND o.source_used = 'chinamoney-lpr'
   AND NOT EXISTS (
        SELECT 1 FROM semantic_observations e
         WHERE e.concept_id = tgt.id AND e.entity_type = o.entity_type
           AND e.entity_id = o.entity_id AND e.date = o.date
           AND e.granularity = 'month' AND e.source_used = '{LANE}')
 ORDER BY tgt.code, o.date;
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dsn", default=os.environ.get("FD_OPEN_DATA_DSN")
                    or os.environ.get("FD_OPEN_DATA_MCP_DATABASE_URL"))
    ap.add_argument("--batch", default=BATCH_DEFAULT)
    ap.add_argument("--emit-sql", action="store_true",
                    help="打印 SQL（配合 --apply/--rollback/--dry-run）")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--apply", action="store_true")
    g.add_argument("--rollback", action="store_true")
    args = ap.parse_args(argv)

    if args.emit_sql:
        if args.apply:
            print(apply_sql(args.batch))
        elif args.rollback:
            print(rollback_sql(args.batch))
        else:
            print(plan_sql())
        return 0

    if not args.dsn:
        raise SystemExit("DSN missing — 传 --dsn 或 export FD_OPEN_DATA_DSN（或用 --emit-sql 交给 psql）")
    import psycopg2
    conn = psycopg2.connect(_dsn(args.dsn))
    try:
        with conn.cursor() as cur:
            if args.dry_run:
                cur.execute(plan_sql())
                rows = cur.fetchall()
                for r in rows:
                    print(f"  + {r[1]} {r[2]} = {r[3]}（源 {r[0]}）")
                print(f"待并入 {len(rows)} 条观测（dry-run，未写库）")
            elif args.rollback:
                cur.execute(rollback_sql(args.batch))
                print("rollback:", cur.fetchone())
            else:
                cur.execute(apply_sql(args.batch))
                print("apply:", cur.fetchone())
        conn.commit()
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
