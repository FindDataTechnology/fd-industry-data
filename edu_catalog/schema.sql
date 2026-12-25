-- education_catalog schema（教育目录库契约；edu-catalog 服务 / 采集加载脚本共用）
--
-- 库位（2026-12-25 重建）：集群共享 PostgreSQL（postgres/postgres-0:5432）
--   database  fd_edu
--   role      fd_edu_owner     —— 库/表 owner（加载脚本、运维用）
--   role      fd_edu_catalog   —— edu-catalog 服务运行角色，最小权限：
--                                SELECT catalog_items / published_items
--                                SELECT, INSERT, DELETE subscriptions
--                                （服务「只读目录、只写订阅」的写面边界在库层强隔离）
--   schema    education_catalog
--
-- 原 canonical fd_open_data（xinru 单机 100.64.0.3:30432）2026-12 起失联；重建时
-- 集群上先建的库名 fd_open_data 随后改名为 fd_edu（canonical fd_open_data 已在
-- 100.64.0.2:5432 复活——避免同名不同物，库名按组件 fd_edu 取）。
-- 本文件即集群重建时的建表 DDL（已与 pg_store.py / normalize.UPSERT 对齐：
-- catalog_items 列 = UPSERT 列表；subscriptions 列 = PGSubscriptionStore 读写列）。
--
-- 应用方式（superuser app）：
--   psql -U app -d fd_edu -f edu_catalog/schema.sql
-- 授权部分按上面角色名执行；新库首次还须：
--   REVOKE ALL ON DATABASE fd_edu FROM PUBLIC;
--   GRANT CONNECT ON DATABASE fd_edu TO fd_edu_catalog;

CREATE SCHEMA IF NOT EXISTS education_catalog;

-- 目录条目：一行 = 一个资源（resource_id 幂等键）；墓碑行（status ∈ withdrawn|merged）
-- 与现行行同表分 status，发布态由 published_items 视图 + 查询面 publish_gate 双重过滤。
CREATE TABLE IF NOT EXISTS education_catalog.catalog_items (
    resource_id      text PRIMARY KEY,
    work_id          text,
    title            text,
    platform         text,
    license          text,
    license_layer    text,
    commercial_ok    boolean,
    body_state       text,
    education_source text,
    source           text,
    source_url       text,
    scraped_at       timestamptz,
    status           text NOT NULL DEFAULT 'active',
    merged_into      text,
    doc              jsonb NOT NULL,
    ingested_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS catalog_items_education_source_idx
    ON education_catalog.catalog_items (education_source);
CREATE INDEX IF NOT EXISTS catalog_items_status_idx
    ON education_catalog.catalog_items (status);

-- 订阅：唯一写面（只由 edu_subscribe / edu_unsubscribe 增删）。
CREATE TABLE IF NOT EXISTS education_catalog.subscriptions (
    id          text PRIMARY KEY,
    kind        text NOT NULL,
    target      text NOT NULL,
    cadence_min integer NOT NULL DEFAULT 1440,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- 发布态视图（供落库对账用）：发布态四字段闸（source_url/source/scraped_at/license）
-- 与查询面 publish_gate 同口径；status 非现行态（withdrawn/merged）不在此列。
CREATE OR REPLACE VIEW education_catalog.published_items AS
SELECT resource_id, work_id, title, platform, license, license_layer, commercial_ok,
       body_state, education_source, source, source_url, scraped_at, status, merged_into,
       doc, ingested_at
FROM education_catalog.catalog_items
WHERE status = 'active'
  AND coalesce(source_url, '') <> ''
  AND coalesce(source, '') <> ''
  AND scraped_at IS NOT NULL
  AND coalesce(license, '') <> '';

-- 运行角色最小权限（不授予写目录/改结构的权限）。
GRANT USAGE ON SCHEMA education_catalog TO fd_edu_catalog;
GRANT SELECT ON education_catalog.catalog_items, education_catalog.published_items TO fd_edu_catalog;
GRANT SELECT, INSERT, DELETE ON education_catalog.subscriptions TO fd_edu_catalog;