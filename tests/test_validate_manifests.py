"""validate_manifests.py：data_period 四值枚举校验（add-fleet-lifecycle-adjudication 1.1）。"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

import validate_manifests as vm  # noqa: E402


def _write_manifest(tmp_path, **fields):
    doc = {"version": "2", "name": "sample", "scanner_mode": "upstream-curated"}
    doc.update(fields)
    d = tmp_path / "spiders" / "sample"
    d.mkdir(parents=True, exist_ok=True)
    p = d / "manifest.yaml"
    p.write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
    return p


def test_valid_data_periods_pass(tmp_path):
    for value in ("day", "month", "year", "irregular"):
        p = _write_manifest(tmp_path, data_period=value)
        assert vm.validate(p) == [], (value, vm.validate(p))


def test_invalid_data_period_rejected(tmp_path):
    p = _write_manifest(tmp_path, data_period="weekly")
    errs = vm.validate(p)
    assert errs and "day/month/year/irregular" in errs[0]


def test_data_period_optional_absent_ok(tmp_path):
    p = _write_manifest(tmp_path)
    assert vm.validate(p) == []


def test_template_sample_with_data_period_passes(tmp_path):
    """模板样例补上 data_period 后必须通过 validate（tasks 1.1 验证口径）。"""
    template = (REPO / "templates" / "new-source" / "manifest.yaml").read_text(encoding="utf-8")
    doc = yaml.safe_load(template.replace("# data_period: day", "data_period: day")
                          .replace("# schedule:", "schedule:"))
    d = tmp_path / "spiders" / "my-source"
    d.mkdir(parents=True)
    p = d / "manifest.yaml"
    p.write_text(yaml.safe_dump(doc), encoding="utf-8")
    assert vm.validate(p) == [], vm.validate(p)


def test_enabled_false_with_schedule_rejected(tmp_path):
    """enabled:false + schedule 是矛盾态：renderer 忽略 false，源会照跑却被平台当 parked。"""
    p = _write_manifest(tmp_path, enabled=False, schedule="4 3 * * *", data_period="day")
    errs = vm.validate(p)
    assert errs and "enabled: false with a non-empty schedule" in errs[0], errs


def test_enabled_false_without_schedule_ok(tmp_path):
    p = _write_manifest(tmp_path, enabled=False)
    assert vm.validate(p) == [], vm.validate(p)


def test_parked_with_schedule_ok(tmp_path):
    p = _write_manifest(tmp_path, parked=True, schedule="4 3 * * *", data_period="day")
    assert vm.validate(p) == [], vm.validate(p)


def test_enabled_true_with_schedule_ok(tmp_path):
    p = _write_manifest(tmp_path, enabled=True, schedule="4 3 * * *", data_period="day")
    assert vm.validate(p) == [], vm.validate(p)


def test_string_limit_rejected(tmp_path):
    p = _write_manifest(tmp_path, limit="20000")
    errs = vm.validate(p)
    assert errs and "limit must be an integer" in errs[0], errs


def test_zero_limit_rejected(tmp_path):
    p = _write_manifest(tmp_path, limit=0)
    errs = vm.validate(p)
    assert errs and "limit must be a positive integer" in errs[0], errs


def test_negative_backoff_rejected(tmp_path):
    p = _write_manifest(tmp_path, backoff_limit=-1)
    errs = vm.validate(p)
    assert errs and "backoff_limit must be >= 0" in errs[0], errs


def test_string_parked_rejected(tmp_path):
    p = _write_manifest(tmp_path, parked="true")
    errs = vm.validate(p)
    assert errs and "parked must be a bool" in errs[0], errs


def test_well_typed_render_fields_pass(tmp_path):
    p = _write_manifest(tmp_path, limit=20000, backoff_limit=0, parked=True)
    assert vm.validate(p) == [], vm.validate(p)


def test_monthly_cadence_on_dom31_rejected(tmp_path):
    p = _write_manifest(tmp_path, schedule="4 3 31 * *", data_period="month")
    errs = vm.validate(p)
    assert errs and "does not exist" in errs[0], errs


def test_irregular_cadence_on_dom30_passes(tmp_path):
    p = _write_manifest(tmp_path, schedule="4 3 30 * *", data_period="irregular")
    assert vm.validate(p) == [], vm.validate(p)


def test_monthly_cadence_on_dom15_passes(tmp_path):
    p = _write_manifest(tmp_path, schedule="4 3 15 * *", data_period="month")
    assert vm.validate(p) == [], vm.validate(p)
