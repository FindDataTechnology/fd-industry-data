"""education_catalog/schema.sql 契约测试（2026-12-25 集群共享 PG 重建）。

把重建 DDL 钉在代码读写面上，避免「schema.sql 与 pg_store/normalize 漂开就炸库」：
- catalog_items 列 ⊇ normalize.UPSERT 的列清单（少一列 = upsert 即报未定义列）；
- subscriptions 列 ⊇ PGSubscriptionStore 读写列；
- published_items 视图在场（counts() 对账用）；
- 运行角色 fd_edu_catalog 在 catalog_items 上只有 SELECT（写面边界在库层强隔离）。
"""
from __future__ import annotations

import re
from pathlib import Path

from edu_catalog.normalize import UPSERT

ROOT = Path(__file__).resolve().parent.parent
DDL = (ROOT / "edu_catalog" / "schema.sql").read_text(encoding="utf-8")


def _table_cols(table: str) -> set[str]:
    m = re.search(rf"CREATE TABLE IF NOT EXISTS education_catalog\.{table} \((.*?)\n\);", DDL, re.S)
    assert m, f"table {table} missing in schema.sql"
    cols: set[str] = set()
    for line in m.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith("--"):
            continue
        cols.add(line.split()[0])
    return cols


def test_catalog_items_covers_upsert_columns() -> None:
    m = re.search(r"INSERT INTO education_catalog\.catalog_items\s*\((.*?)\)\s*VALUES", UPSERT, re.S)
    assert m, "UPSERT INSERT column list not found"
    upsert_cols = {c.strip() for c in m.group(1).replace("\n", " ").split(",") if c.strip()}
    assert upsert_cols, "empty column list"
    missing = upsert_cols - _table_cols("catalog_items")
    assert not missing, f"schema.sql 缺 UPSERT 列: {sorted(missing)}"


def test_subscriptions_covers_store_columns() -> None:
    cols = _table_cols("subscriptions")
    assert {"id", "kind", "target", "cadence_min", "created_at"} <= cols, cols


def test_published_items_view_present() -> None:
    assert re.search(r"CREATE OR REPLACE VIEW education_catalog\.published_items AS", DDL)
    view = DDL.split("CREATE OR REPLACE VIEW education_catalog.published_items AS", 1)[1].split(";", 1)[0]
    for gate in ("source_url", "source", "scraped_at", "license"):
        assert gate in view, f"published_items 视图缺发布态闸字段 {gate}"


def test_app_role_read_only_on_catalog() -> None:
    """fd_edu_catalog 不得被授予 catalog_items 的写权限（spec cap2 R1 写面边界）。"""
    grants = [ln.strip() for ln in DDL.splitlines()
              if "GRANT" in ln and "fd_edu_catalog" in ln and not ln.strip().startswith("--")]
    assert any("SELECT ON education_catalog.catalog_items" in g for g in grants), grants
    for g in grants:
        if "catalog_items" in g:
            for verb in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "ALL"):
                assert verb not in g.split(" ON ")[0], f"catalog_items 不应授 {verb}: {g}"
    sub_grants = [g for g in grants if "subscriptions" in g]
    assert sub_grants and "INSERT" in sub_grants[0] and "DELETE" in sub_grants[0], sub_grants