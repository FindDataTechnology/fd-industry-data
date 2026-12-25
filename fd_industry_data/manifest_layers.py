"""L1/L2 分层清单：采集清单与数据契约分文件存放（数据分层契约 v0 §4）。

``spiders/<src>/manifest.yaml`` 是 **L1 取数面**清单：只描述「怎么取、怎么跑」——
``source_url / schedule / schedule_tz / site / auth_profile / requires_env /
limit_kind / limit / 出口 / functions[].command/parameters`` 等。

属于 **L2 数据面** 的三段内联字段从 manifest 拆到同目录两个文件：

- ``dataset.yaml``  —— DatasetSpec 声明：
  ``datasets: [{command, dataset_id, period_field?, columns, grain?, quality?, title?}]``
  （每个 ``functions[].command`` 一份；``period_field`` 即原 ``data_period_field``，
  ``columns`` 即原 ``functions[].columns``）
- ``bindings.yaml`` —— ConceptBinding + 实体面：
  ``bindings: [{column, concept, entity_type?, measure?, unit?, frequency?, ...}]``
  与 ``entities: [{entity_type, coverage}]``（即原 ``concepts`` / ``entities``）

读取方一律走本模块的访问器（``columns_for_command`` / ``period_field_for`` /
``concepts_for`` / ``entities_for``）：先读新文件，读不到再回退到旧 manifest 的
内联字段 —— 过渡期兼容；``validate_manifests.py`` 会把仍留在 manifest 里的 L2
字段报为违规，``scripts/split_manifest_layers.py`` 负责迁移。
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

MANIFEST_FILE = "manifest.yaml"
DATASET_FILE = "dataset.yaml"
BINDINGS_FILE = "bindings.yaml"
SCHEMA_VERSION = "1"

#: 属于 L2、不得留在 L1 manifest 顶层的键（原样搬进 dataset.yaml / bindings.yaml）
L2_TOP_KEYS = ("data_period_field", "concepts", "entities")
#: 属于 L2、不得留在 functions[] 条目里的键
L2_FUNCTION_KEYS = ("columns",)

#: 已有 L2 DatasetSpec 的 dataset_id 以此为准（fd-open-data-mcp layers/dounan_pilot.py
#: 的 ``dounan-flower-price.quotes``）；未列出的源默认
#: 单 dataset → ``<source_id>.main``，多 dataset → ``<source_id>.<command>``。
DATASET_ID_OVERRIDES: dict[str, dict[str, str]] = {
    "dounan-flower-price": {"run_dounan_flower_price": "dounan-flower-price.quotes"},
}
DATASET_TITLE_OVERRIDES: dict[str, str] = {
    "dounan-flower-price.quotes": "昆明斗南花卉市场日价",
}


# ── 路径与底层读取 ──────────────────────────────────────────────────────


def manifest_path(spider_dir: str | Path) -> Path:
    return Path(spider_dir) / MANIFEST_FILE


def dataset_path(spider_dir: str | Path) -> Path:
    return Path(spider_dir) / DATASET_FILE


def bindings_path(spider_dir: str | Path) -> Path:
    return Path(spider_dir) / BINDINGS_FILE


def _read_yaml(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    return doc if isinstance(doc, dict) else None


def load_manifest(spider_dir: str | Path) -> dict | None:
    return _read_yaml(manifest_path(spider_dir))


def load_dataset_spec(spider_dir: str | Path) -> dict | None:
    """``dataset.yaml`` 解析结果；文件缺失/坏 YAML 返回 None。"""
    return _read_yaml(dataset_path(spider_dir))


def load_bindings(spider_dir: str | Path) -> dict | None:
    """``bindings.yaml`` 解析结果；文件缺失/坏 YAML 返回 None。"""
    return _read_yaml(bindings_path(spider_dir))


# ── 访问器（新文件优先，旧 manifest 内联字段回退） ──────────────────────


def _datasets_of(spec: dict | None) -> list[dict]:
    if not isinstance(spec, dict):
        return []
    raw = spec.get("datasets")
    if not isinstance(raw, list):
        return []
    return [d for d in raw if isinstance(d, dict)]


def datasets_for(spider_dir: str | Path) -> list[dict]:
    return _datasets_of(load_dataset_spec(spider_dir))


def _pick_dataset(datasets: list[dict], command: str | None) -> dict | None:
    if not datasets:
        return None
    if command is not None:
        for d in datasets:
            if d.get("command") == command:
                return d
        return None
    return datasets[0]


def _legacy_functions(manifest: dict | None) -> list[dict]:
    if not isinstance(manifest, dict):
        return []
    raw = manifest.get("functions")
    if not isinstance(raw, list):
        return []
    return [f for f in raw if isinstance(f, dict)]


def _column_dicts(raw: Any) -> list[dict]:
    out: list[dict] = []
    if not isinstance(raw, list):
        return out
    for item in raw:
        if isinstance(item, dict):
            out.append(item)
        elif isinstance(item, str):
            out.append({"name": item})
    return out


def columns_for_command(
    spider_dir: str | Path,
    command: str | None = None,
    *,
    manifest: dict | None = None,
) -> list[dict]:
    """某 command 的列声明（list of dict，至少含 ``name``）。

    先读 ``dataset.yaml``（按 command 匹配；未给 command 时取第一份 /
    只有一份时取那一份）；dataset.yaml 不存在或没写该 command 时，回退到旧
    manifest 的 ``functions[].columns``。
    """
    spec = load_dataset_spec(spider_dir)
    ds = _pick_dataset(_datasets_of(spec), command)
    if ds is not None and "columns" in ds:
        return _column_dicts(ds.get("columns"))
    if manifest is None:
        manifest = load_manifest(spider_dir)
    for fn in _legacy_functions(manifest):
        if command is None or fn.get("command") == command:
            return _column_dicts(fn.get("columns"))
    return []


def column_names_for_command(
    spider_dir: str | Path,
    command: str | None = None,
    *,
    manifest: dict | None = None,
) -> list[str]:
    return [
        str(c.get("name"))
        for c in columns_for_command(spider_dir, command, manifest=manifest)
        if c.get("name")
    ]


def period_field_for(
    spider_dir: str | Path,
    command: str | None = None,
    *,
    manifest: dict | None = None,
) -> str | None:
    """DatasetSpec.period_field（原 manifest 的 ``data_period_field``）。"""
    spec = load_dataset_spec(spider_dir)
    datasets = _datasets_of(spec)
    if command is not None:
        ds = _pick_dataset(datasets, command)
        field = ds.get("period_field") if ds else None
        if isinstance(field, str) and field.strip():
            return field.strip()
    for d in datasets:
        field = d.get("period_field")
        if isinstance(field, str) and field.strip():
            return field.strip()
    if manifest is None:
        manifest = load_manifest(spider_dir)
    if isinstance(manifest, dict):
        field = manifest.get("data_period_field")
        if isinstance(field, str) and field.strip():
            return field.strip()
    return None


def bindings_for(spider_dir: str | Path, *, manifest: dict | None = None) -> list[dict]:
    """ConceptBinding 列表（原 manifest 的 ``concepts``）。"""
    doc = load_bindings(spider_dir)
    if isinstance(doc, dict) and isinstance(doc.get("bindings"), list):
        return [b for b in doc["bindings"] if isinstance(b, dict)]
    if manifest is None:
        manifest = load_manifest(spider_dir)
    if isinstance(manifest, dict) and isinstance(manifest.get("concepts"), list):
        return [b for b in manifest["concepts"] if isinstance(b, dict)]
    return []


def entities_for(spider_dir: str | Path, *, manifest: dict | None = None) -> list[dict]:
    """实体覆盖面声明（原 manifest 的 ``entities``）。"""
    doc = load_bindings(spider_dir)
    if isinstance(doc, dict) and isinstance(doc.get("entities"), list):
        return [e for e in doc["entities"] if isinstance(e, dict)]
    if manifest is None:
        manifest = load_manifest(spider_dir)
    if isinstance(manifest, dict) and isinstance(manifest.get("entities"), list):
        return [e for e in manifest["entities"] if isinstance(e, dict)]
    return []


# ── 拆分（迁移脚本与校验共用） ──────────────────────────────────────────


def l2_leaks(manifest: dict | None) -> list[str]:
    """L1 manifest 里仍残留的 L2 字段路径（空列表 = 干净）。"""
    if not isinstance(manifest, dict):
        return []
    leaks = [k for k in L2_TOP_KEYS if k in manifest]
    for i, fn in enumerate(_legacy_functions(manifest)):
        for k in L2_FUNCTION_KEYS:
            if k in fn:
                leaks.append(f"functions[{i}].{k}")
    return leaks


def dataset_id_for(source_id: str, command: str, n_datasets: int) -> str:
    override = DATASET_ID_OVERRIDES.get(source_id, {}).get(command)
    if override:
        return override
    if n_datasets <= 1:
        return f"{source_id}.main"
    return f"{source_id}.{command}"


def split_document(manifest: dict, source_id: str) -> tuple[dict, dict | None, dict | None]:
    """把一份旧式 manifest 文档拆成 ``(l1_manifest, dataset_doc, bindings_doc)``。

    - 输入不改；返回新的 dict。
    - 没有可用 L2 内容时对应文档为 None（不写空文件）。
    - 只有含 ``columns`` 的 functions[] 条目才形成 dataset；``data_period_field``
      落到第一份 dataset 的 ``period_field``（原字段是 manifest 级的）。
    """
    new_manifest = copy.deepcopy(manifest)
    for key in L2_TOP_KEYS:
        new_manifest.pop(key, None)

    funcs = _legacy_functions(new_manifest)
    conned = [f for f in funcs if isinstance(f.get("columns"), list) and f.get("columns")]
    n = len(conned)
    period_field = manifest.get("data_period_field")
    datasets: list[dict] = []
    for fn in conned:
        command = str(fn.get("command") or "")
        ds_id = dataset_id_for(source_id, command, n)
        entry: dict[str, Any] = {"command": command, "dataset_id": ds_id}
        if ds_id in DATASET_TITLE_OVERRIDES:
            entry["title"] = DATASET_TITLE_OVERRIDES[ds_id]
        if len(datasets) == 0 and isinstance(period_field, str) and period_field.strip():
            entry["period_field"] = period_field.strip()
        entry["columns"] = _column_dicts(fn.get("columns"))
        datasets.append(entry)
    for fn in funcs:
        for key in L2_FUNCTION_KEYS:
            fn.pop(key, None)

    dataset_doc: dict | None = None
    if datasets:
        dataset_doc = {"version": SCHEMA_VERSION, "source_id": source_id, "datasets": datasets}

    concepts = manifest.get("concepts") if isinstance(manifest.get("concepts"), list) else []
    entities = manifest.get("entities") if isinstance(manifest.get("entities"), list) else []
    bindings_doc: dict | None = None
    if concepts or entities:
        bindings_doc = {
            "version": SCHEMA_VERSION,
            "source_id": source_id,
            "bindings": [c for c in concepts if isinstance(c, dict)],
            "entities": [e for e in entities if isinstance(e, dict)],
        }
    return new_manifest, dataset_doc, bindings_doc