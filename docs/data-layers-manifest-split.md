# 爬虫清单 L1/L2 分文件（数据分层契约 v0 §4 落地）

状态：2026-12-26 落地 · 对应契约：`fd-open-data-mcp/docs/data-layers-contract.md` §4
实现：`fd_industry_data/manifest_layers.py`（访问器 + 拆分）· 迁移脚本：`scripts/split_manifest_layers.py`

## 文件布局（`spiders/<src>/`）

| 文件 | 层 | 内容 |
|---|---|---|
| `manifest.yaml` | **L1 取数面** | 怎么取、怎么跑：`name/label/source_url/site/schedule/schedule_tz/data_period/limit_kind/limit/auth_profile/requires_env/fetch`、`functions[].command/parameters` 等 |
| `dataset.yaml` | **L2 数据面** | DatasetSpec：`datasets[]`，每项 `{command, dataset_id, columns, period_field?, grain?, quality?, title?}` |
| `bindings.yaml` | **L2 语义面** | ConceptBinding + 实体面：`bindings[]`（`column → concept`，含 entity_type/measure/unit/frequency）与 `entities[]` |

`manifest.yaml` **不得**再出现 L2 字段：`functions[].columns`、`concepts`、`entities`、
`data_period_field`（`validate_manifests.py` 会报违规并指向迁移脚本）。

### dataset.yaml 形状

```yaml
version: "1"
source_id: dounan-flower-price       # = 目录名
datasets:
  - command: run_dounan_flower_price  # 对应 manifest functions[].command
    dataset_id: dounan-flower-price.quotes   # 已有 L2 试点 id；缺省 <src>.main（单）/ <src>.<command>（多）
    title: 昆明斗南花卉市场日价
    period_field: price_date        # 原 data_period_field（只落第一份 dataset）
    grain: [price_date, item, unit] # 可选：唯一键列
    columns: [{name, type, description, ...}]
    quality: [{kind, ...}]           # 可选：质量断言（见契约 §2.3）
```

### bindings.yaml 形状

```yaml
version: "1"
source_id: dounan-flower-price
bindings:
  - column: price_avg
    concept: price.flower.dounan.avg
    entity_type: commodity
    measure: price
    unit: currency_cny
    frequency: daily
entities:
  - entity_type: commodity
    coverage: universe
```

## 读法（唯一入口：`fd_industry_data.manifest_layers`）

| 访问器 | 读什么 | 旧式回退 |
|---|---|---|
| `columns_for_command(spider_dir, command=None)` | `dataset.yaml` 里该 command 的 `columns` | manifest `functions[].columns` |
| `period_field_for(spider_dir)` | `dataset.yaml` 的 `period_field` | manifest `data_period_field` |
| `bindings_for(spider_dir)` | `bindings.yaml` 的 `bindings` | manifest `concepts` |
| `entities_for(spider_dir)` | `bindings.yaml` 的 `entities` | manifest `entities` |
| `l2_leaks(manifest_doc)` | L1 manifest 残留的 L2 字段路径 | — |

改过的消费方：`runner_cli`（水位字段）、`health/inspector`（声明失配）、
`scripts/land_source`（落盘即拆分）、`scripts/import_manifest`、`scripts/declare_data_period_field`
（`--apply` 写 dataset.yaml）、`scripts/d_bucket_judgement`、`scripts/validate_manifests`（L1 leak +
dataset/bindings 校验）、`scripts/conformance_gate`（columns 形状）；跨仓：`fd-open-data-mcp`
`ingest_declarations.classify_*`（读 bindings.yaml 的 concepts 判 price_like）。
新源模板 `templates/new-source/` 已拆成三份文件。

## 迁移

```bash
python3 scripts/split_manifest_layers.py --check   # 干跑：报告待拆源
python3 scripts/split_manifest_layers.py           # 全部（幂等：已拆的 skip）
python3 scripts/split_manifest_layers.py spiders/<src>
```

- 文本手术：L1 manifest 的注释**原样保留**，只删块；删后用 `yaml.safe_load` 回读断言
  「删后 == `split_document()` 的结果」，不一致整份跳过（`--check` 实测 162/162 无损）。
- 幂等：`l2_leaks` 为空即 skip，不重写文件。
- 2026-12-26 全仓迁移结果：168 个 manifest，162 个拆分（160 份 dataset.yaml、151 份
  bindings.yaml），6 个旧式源本来就没有 L2 字段。