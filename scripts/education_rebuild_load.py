#!/usr/bin/env python3
"""教育目录重建加载器（2026-12-25）。

背景：canonical fd_open_data 在 xinru 单机（100.64.0.3:30432）失联，教育目录
`education_catalog` 在集群共享 PG（postgres/postgres-0）的 `fd_open_data` 库重建。
原先两个手工入口 `education_batch_load.py`（七通道）与 `education_oer_first_load.py`
（三聚合器）任一通道失败都会整批中断；重建时上游有的源会挂（2026-12-25 实测
gutendex 检索端点超时、wikibooks 需出海代理），所以这里合成**逐通道容错**的一跑：

- 单通道失败只把 (channel, error) 记进失败表，不拖垮整批；
- 已采到的行照常走同一份 `edu_catalog.normalize.norm/UPSERT`（幂等 upsert，重跑安全）；
- 收尾打印落库对账（catalog_items by education_source / published by license_layer）；
- 有通道失败时退出码 1（部分成功仍已提交），全成功 0，全失败/无行 2。

用法：
  cd fd-industry-data
  FD_OPEN_DATA_DSN=postgresql://... python scripts/education_rebuild_load.py
  FD_OPEN_DATA_DSN=... python scripts/education_rebuild_load.py --only openalex,ocw
  FD_OPEN_DATA_DSN=... python scripts/education_rebuild_load.py --light   # 不取正文（arxiv/epmc 只取元数据）
  HTTPS_PROXY=http://<egress> python ...   # 出海代理（同 spiders/education_oer_aggregators 约定）

DSN 只走环境（FD_OPEN_DATA_DSN），源码零口令。
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import traceback
from pathlib import Path

import psycopg
from psycopg.types.json import Json

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from edu_catalog.normalize import UPSERT, norm as _norm  # noqa: E402  单一真源（驱动无关）

DSN = os.environ.get("FD_OPEN_DATA_DSN")
if not DSN:
    raise SystemExit("FD_OPEN_DATA_DSN missing — export the owner DSN first")

PODCAST_KEYWORDS = ["science", "history", "language learning", "programming",
                    "finance", "philosophy", "书籍 历史", "科学", "财经", "学习"]


def norm(row: dict) -> dict:
    """共享 norm() 的 doc 是纯 dict；本脚本用 psycopg3，须裹 Json 才适配 jsonb 列。"""
    n = _norm(row)
    if n:
        n["doc"] = Json(n["doc"])
    return n


def _openalex(light: bool = False) -> list[dict]:
    from spiders.education_openalex.spider import run_education_openalex
    return run_education_openalex(limit=2000, phase="skeleton", education_source="subfield_3304")


def _epmc(light: bool = False) -> list[dict]:
    from spiders.education_oa_fulltext.spider import run_education_epmc_oa
    return run_education_epmc_oa(limit=100, fetch_bodies=not light)


def _arxiv(light: bool = False) -> list[dict]:
    from spiders.education_oa_fulltext.spider import run_education_arxiv_new
    return run_education_arxiv_new(limit=30, fetch_bodies=not light)


def _ocw(light: bool = False) -> list[dict]:
    from spiders.education_cc_courses.spider import run_ocw_catalog
    return run_ocw_catalog(limit=3000)


def _openedx(light: bool = False) -> list[dict]:
    from spiders.education_cc_courses.spider import run_openedx_catalog
    return run_openedx_catalog(limit=600)


def _podcast(light: bool = False) -> list[dict]:
    from spiders.education_podcast.spider import run_podcast_seed
    return run_podcast_seed(keywords=PODCAST_KEYWORDS, countries=["us", "cn"], limit=30)


def _gutendex(light: bool = False) -> list[dict]:
    from spiders.education_oer_aggregators.spider import run_gutendex_catalog
    return run_gutendex_catalog(query="education", limit=50)


def _wikibooks(light: bool = False) -> list[dict]:
    from spiders.education_oer_aggregators.spider import run_wikibooks_catalog
    return run_wikibooks_catalog(query="textbook", limit=50)


def _doab(light: bool = False) -> list[dict]:
    from spiders.education_oer_aggregators.spider import run_doab_oai_harvest
    return run_doab_oai_harvest(limit=50)


#: 通道表（顺序：先目录骨架/课程，再论文正文，再播客，再 OER 聚合器）
CHANNELS = [
    ("openalex", _openalex),
    ("ocw", _ocw),
    ("openedx", _openedx),
    ("epmc", _epmc),
    ("arxiv", _arxiv),
    ("podcast", _podcast),
    ("wikibooks", _wikibooks),
    ("doab", _doab),
    ("gutendex", _gutendex),
]


def collect(selected: set[str] | None, light: bool = False) -> tuple[list[dict], dict[str, int], dict[str, str]]:
    """逐通道采集；返回 (deduped rows, per-channel raw counts, failures)。"""
    raw_by_channel: dict[str, int] = {}
    failures: dict[str, str] = {}
    seen: dict[str, dict] = {}
    for name, fn in CHANNELS:
        if selected and name not in selected:
            continue
        t0 = time.time()
        try:
            rows = fn(light)
        except Exception as e:  # noqa: BLE001 - 单通道失败不拖垮整批
            failures[name] = f"{type(e).__name__}: {e}"
            print(f"[{name}] FAILED after {time.time() - t0:.1f}s: {failures[name]}")
            traceback.print_exc(limit=2)
            continue
        raw_by_channel[name] = len(rows)
        kept = 0
        for r in rows:
            n = norm(r)
            if not n:
                continue
            seen[n["resource_id"]] = n  # 跨通道按 resource_id 去重（后到覆盖，upsert 幂等）
            kept += 1
        print(f"[{name}] collected {len(rows)} rows ({kept} normalized) in {time.time() - t0:.1f}s")
    return list(seen.values()), raw_by_channel, failures


def main() -> int:
    ap = argparse.ArgumentParser(description="教育目录重建加载器（逐通道容错）")
    ap.add_argument("--only", default="", help="逗号分隔通道名子集，如 openalex,ocw,oer")
    ap.add_argument("--light", action="store_true", help="不取正文：arxiv/epmc 只取元数据（body_state=link_only，网络慢/重建用）")
    args = ap.parse_args()
    selected = {s.strip() for s in args.only.split(",") if s.strip()} or None

    rows, raw_by_channel, failures = collect(selected, light=args.light)
    print(f"\nupserting {len(rows)} rows (deduped from {sum(raw_by_channel.values())} raw)")
    if not rows:
        print("no rows collected — nothing upserted; failures:", failures)
        return 2

    with psycopg.connect(DSN) as conn:
        with conn.cursor() as cur:
            cur.executemany(UPSERT, rows)
        conn.commit()
        with conn.cursor() as cur:
            cur.execute("SELECT education_source, count(*) FROM education_catalog.catalog_items "
                        "GROUP BY 1 ORDER BY 2 DESC")
            print("\n== catalog_items by education_source ==")
            for src, cnt in cur.fetchall():
                print(f"  {src}: {cnt}")
            cur.execute("SELECT license_layer, count(*) FROM education_catalog.published_items "
                        "GROUP BY 1 ORDER BY 2 DESC")
            print("\n== published by license_layer ==")
            for lay, cnt in cur.fetchall():
                print(f"  {lay}: {cnt}")
            cur.execute("SELECT count(*) FROM education_catalog.catalog_items")
            total = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM education_catalog.published_items")
            pub = cur.fetchone()[0]
            print(f"\ntotal={total}  published={pub}")

    if failures:
        print("\n== channel failures (partial) ==")
        for name, err in failures.items():
            print(f"  {name}: {err}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())