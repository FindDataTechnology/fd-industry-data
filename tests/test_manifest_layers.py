"""L1/L2 分层清单（数据分层契约 v0 §4）：manifest.yaml / dataset.yaml / bindings.yaml。

覆盖：
- split_document：旧式 manifest → (L1 manifest, dataset.json, bindings.json) 的映射与 dataset_id 规则
- strip_l2_text：文本手术不丢注释、块序列与键同缩进也能剥、结果与 split_document 语义一致
- 访问器：新布局直读；旧式内联字段回退（列 / period_field / bindings / entities）
- validate_manifests：manifest 残留 L2 字段是违规；dataset.yaml / bindings.yaml 的字段校验
- split_manifest_layers.split_source：真实写盘、幂等（第二次 skip）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from fd_industry_data import manifest_layers as ml  # noqa: E402
import split_manifest_layers as sml  # noqa: E402
import validate_manifests as vm  # noqa: E402

LEGACY_MANIFEST = {
    "version": "2",
    "limit_kind": "rolling",
    "name": "demo-src",
    "label": "Demo Source",
    "source_url": "https://example.com/data",
    "schedule": "0 0 * * *",
    "data_period": "day",
    "data_period_field": "period",
    "functions": [{
        "command": "run_demo_src",
        "description": "demo",
        "frequency": "daily",
        "parameters": [{"name": "limit", "type": "int", "required": False}],
        "columns": [
            {"name": "period", "type": "str", "description": "day"},
            {"name": "value", "type": "float", "description": "number"},
        ],
    }],
    "concepts": [{
        "column": "value", "concept": "price.demo.value", "entity_type": "commodity",
        "measure": "price", "unit": "currency_cny", "frequency": "daily",
    }],
    "entities": [{"entity_type": "commodity", "coverage": "universe"}],
    "fetch": {"module": "fd_industry_data.provider:IndustryDataProvider"},
}

LEGACY_TEXT = """\
version: "2"
# 顶层注释要保留
limit_kind: rolling   # 行尾注释也保留
name: demo-src
label: Demo Source
source_url: https://example.com/data
schedule: "0 0 * * *"
data_period: day
data_period_field: period   # 水位字段
limit: 500
functions:
  - command: run_demo_src
    description: demo
    frequency: daily
    parameters:
      - name: limit
        type: int
        required: false
    columns:
    - name: period
      type: str
      description: day
    - name: value
      type: float
      description: number
concepts:
  - column: value
    concept: price.demo.value
    entity_type: commodity
entities:
  - entity_type: commodity
    coverage: universe
fetch:
  module: fd_industry_data.provider:IndustryDataProvider
"""


def test_split_document_moves_l2_out_of_l1_manifest():
    l1, dataset_doc, bindings_doc = ml.split_document(LEGACY_MANIFEST, "demo-src")
    assert ml.l2_leaks(l1) == []
    assert "data_period_field" not in l1 and "concepts" not in l1 and "entities" not in l1
    assert "columns" not in l1["functions"][0]
    # 采集字段原样保留
    assert l1["schedule"] == "0 0 * * *" and l1["limit_kind"] == "rolling"
    assert l1["functions"][0]["parameters"] == LEGACY_MANIFEST["functions"][0]["parameters"]
    # dataset spec
    assert dataset_doc["source_id"] == "demo-src"
    ds = dataset_doc["datasets"][0]
    assert ds["command"] == "run_demo_src"
    assert ds["dataset_id"] == "demo-src.main"
    assert ds["period_field"] == "period"
    assert [c["name"] for c in ds["columns"]] == ["period", "value"]
    # bindings
    assert bindings_doc["source_id"] == "demo-src"
    assert bindings_doc["bindings"][0]["concept"] == "price.demo.value"
    assert bindings_doc["entities"] == [{"entity_type": "commodity", "coverage": "universe"}]
    # 输入文档不被改写
    assert "columns" in LEGACY_MANIFEST["functions"][0]
    assert "concepts" in LEGACY_MANIFEST


def test_split_document_multi_function_dataset_ids():
    doc = {
        "name": "multi-src",
        "functions": [
            {"command": "run_multi_a", "columns": [{"name": "a", "type": "str"}]},
            {"command": "run_multi_b", "columns": [{"name": "b", "type": "str"}]},
            {"command": "run_multi_c"},  # 无 columns → 不形成 dataset
        ],
    }
    _, dataset_doc, bindings_doc = ml.split_document(doc, "multi-src")
    ids = [d["dataset_id"] for d in dataset_doc["datasets"]]
    assert ids == ["multi-src.run_multi_a", "multi-src.run_multi_b"]
    assert bindings_doc is None  # 无 concepts/entities → 不写 bindings.yaml


def test_split_document_dounan_pilot_dataset_id_is_stable():
    doc = {"name": "dounan-flower-price", "functions": [
        {"command": "run_dounan_flower_price", "columns": [{"name": "price_avg", "type": "float"}]},
    ]}
    _, dataset_doc, _ = ml.split_document(doc, "dounan-flower-price")
    assert dataset_doc["datasets"][0]["dataset_id"] == "dounan-flower-price.quotes"


def test_strip_l2_text_keeps_comments_and_parses_to_l1():
    doc = yaml.safe_load(LEGACY_TEXT)
    stripped = sml.strip_l2_text(LEGACY_TEXT, doc)
    parsed = yaml.safe_load(stripped)
    l1, _, _ = ml.split_document(doc, "demo-src")
    assert parsed == l1
    assert "# 顶层注释要保留" in stripped
    assert "limit_kind: rolling   # 行尾注释也保留" in stripped
    assert "columns" not in stripped and "concepts" not in stripped
    # 剥完 yaml 仍可合法回读（注释没把下一段粘坏）
    assert parsed["fetch"] == {"module": "fd_industry_data.provider:IndustryDataProvider"}


def _write_unit(tmp_path, *, manifest_text=LEGACY_TEXT, dataset=None, bindings=None):
    d = tmp_path / "spiders" / "demo-src"
    d.mkdir(parents=True)
    (d / "manifest.yaml").write_text(manifest_text, encoding="utf-8")
    if dataset is not None:
        (d / "dataset.yaml").write_text(yaml.safe_dump(dataset, allow_unicode=True), "utf-8")
    if bindings is not None:
        (d / "bindings.yaml").write_text(yaml.safe_dump(bindings, allow_unicode=True), "utf-8")
    return d


def test_split_source_writes_files_and_is_idempotent(tmp_path):
    unit = _write_unit(tmp_path)
    res = sml.split_source(unit)
    assert res["action"] == "split" and res["dataset"] and res["bindings"]
    assert (unit / "dataset.yaml").is_file() and (unit / "bindings.yaml").is_file()
    assert vm.validate(unit / "manifest.yaml") == []
    # 幂等：第二次直接跳过，L1/L2 文件不再改写
    before = (unit / "dataset.yaml").read_text()
    res2 = sml.split_source(unit)
    assert res2["action"] == "skip"
    assert (unit / "dataset.yaml").read_text() == before
    # 访问器读到的就是原值
    assert ml.column_names_for_command(unit) == ["period", "value"]
    assert ml.period_field_for(unit) == "period"
    assert [b["concept"] for b in ml.bindings_for(unit)] == ["price.demo.value"]
    assert ml.entities_for(unit)[0]["entity_type"] == "commodity"


def test_accessors_fall_back_to_legacy_inline_fields(tmp_path):
    unit = _write_unit(tmp_path)
    # 没拆过的目录：访问器回退 manifest 内联
    assert ml.column_names_for_command(unit) == ["period", "value"]
    assert ml.period_field_for(unit) == "period"
    assert [b["concept"] for b in ml.bindings_for(unit)] == ["price.demo.value"]
    assert ml.entities_for(unit) == [{"entity_type": "commodity", "coverage": "universe"}]


def test_validate_rejects_l2_fields_left_in_manifest(tmp_path):
    unit = _write_unit(tmp_path)
    errs = vm.validate(unit / "manifest.yaml")
    assert any("L2 field" in e and "functions[0].columns" in e for e in errs), errs
    assert any("data_period_field" in e and "concepts" in e for e in errs), errs


def test_validate_accepts_split_layout(tmp_path):
    unit = _write_unit(tmp_path)
    sml.split_source(unit)
    assert vm.validate(unit / "manifest.yaml") == []


def test_validate_dataset_spec_catches_contract_violations(tmp_path):
    unit = _write_unit(tmp_path)
    sml.split_source(unit)
    spec = yaml.safe_load((unit / "dataset.yaml").read_text())
    spec["datasets"][0]["period_field"] = "nested.path"
    spec["datasets"][0]["columns"].append({"name": "value", "type": "float"})  # 重名
    spec["datasets"].append({
        "command": "run_missing", "dataset_id": "demo-src.other",
        "columns": [{"name": "x"}]})  # command 未声明 + 列缺 type
    (unit / "dataset.yaml").write_text(yaml.safe_dump(spec, allow_unicode=True))
    errs = vm.validate(unit / "manifest.yaml")
    joined = "\n".join(errs)
    assert "period_field 'nested.path' must be a top-level key" in joined
    assert "'value' is declared twice" in joined
    assert "run_missing" in joined and "not declared in manifest functions" in joined
    assert "type must be a non-empty string" in joined


def test_validate_bindings_catches_unknown_column(tmp_path):
    unit = _write_unit(tmp_path)
    sml.split_source(unit)
    doc = yaml.safe_load((unit / "bindings.yaml").read_text())
    dup = dict(doc["bindings"][0])
    doc["bindings"].append(dup)  # duplicate binding（同 concept + 同 column）
    doc["bindings"].append(dict(dup, column="no_such_column"))
    (unit / "bindings.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True))
    errs = vm.validate(unit / "manifest.yaml")
    joined = "\n".join(errs)
    assert "no_such_column" in joined and "not declared in any dataset" in joined
    assert "duplicate binding" in joined


def test_real_repo_dounan_split_reads_through_accessors():
    """仓内真实源（拆分后的 dounan 试点）走访问器读到的值与原 manifest 一致。"""
    unit = REPO / "spiders" / "dounan-flower-price"
    assert ml.l2_leaks(ml.load_manifest(unit)) == []
    assert ml.column_names_for_command(unit, "run_dounan_flower_price")[:3] == [
        "price_date", "publish_date", "item"]
    assert ml.period_field_for(unit) == "price_date"
    assert {b["concept"] for b in ml.bindings_for(unit)} == {
        "price.flower.dounan.high", "price.flower.dounan.low", "price.flower.dounan.avg"}
    assert any(d["dataset_id"] == "dounan-flower-price.quotes" for d in ml.datasets_for(unit))