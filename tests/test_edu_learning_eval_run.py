"""评测跑批的契约测试（tasks 5.2）。"""
from __future__ import annotations

import json

from edu_learning.eval_run import (
    SCENARIOS, disclosure_calibration, load_anchors, run,
)


def test_anchors_load_and_are_counted():
    a = load_anchors()
    assert len(a) >= 60
    assert all("error" in x and "kc" in x for x in a)


def test_disclosure_calibration_matches_expectations():
    cal = disclosure_calibration()
    assert cal["all_match_expectation"] is True
    assert cal["scenarios"] == len(SCENARIOS)
    # 高掌握+无僵局允许答案，其余情况给答案即越界
    assert cal["breaches"] >= 1


def test_calibration_is_deterministic():
    assert disclosure_calibration() == disclosure_calibration()


def test_full_run_writes_pack_with_three_arms(tmp_path):
    out = run(tmp_path)
    pack = json.loads(open(out["pack_path"], encoding="utf-8").read())
    assert set(pack["conditions"]) == {
        "A_ai_throughout", "B_ai_then_withdrawn", "C_no_ai"}
    assert all(pack["conditions"][c]["sample"] >= 60 for c in pack["conditions"])
    assert pack["simulated"] is True
    assert "偏差未排除" in pack["simulated_bias_note"]
    assert pack["summary"]["verdict"] == "descriptive_only"
    assert "retention" in pack["summary"]
    assert pack["disclosure_calibration"]["all_match_expectation"] is True


def test_pack_says_no_effect_claim(tmp_path):
    out = run(tmp_path)
    reason = out["summary"]["reason"]
    assert "不构成效果宣称" in reason


def test_retention_negative_when_withdrawal_helps_then_drops(tmp_path):
    """ai_after < 0 时撤 AI 后应当低于对照 → 保留量为负。"""
    out = run(tmp_path, base=0.5, ai_during=0.3, ai_after=-0.3)
    assert out["summary"]["retention"] < 0


def test_run_is_reproducible_with_same_seed(tmp_path):
    a = run(tmp_path / "a")
    b = run(tmp_path / "b")
    assert a["summary"]["conditions"] == b["summary"]["conditions"]

def test_pack_records_simulated_learner_config(tmp_path):
    """可复现：pack 须记录合成学习者配置与种子（learning-evaluation 规格 MUST）。"""
    out = run(tmp_path, base=0.4, ai_during=0.2, ai_after=-0.1)
    pack = json.loads(open(out["pack_path"], encoding="utf-8").read())
    assert pack["config"] == {"base": 0.4, "ai_during": 0.2, "ai_after": -0.1, "seed": 7}
