"""教学策略契约测试（tasks 3.x）。"""
from __future__ import annotations

import pytest

from edu_learning.policy import (
    ACTIONS, IMPASSE_TYPES, POLICY_VERSION, AuditLog, PolicyError, TurnSignals,
    band, classify_impasse, disclosure_verdict, select_action,
)


def sig(text="", mastery=0.5, no_progress=0, repeated=False, fails=0):
    return TurnSignals(learner_text=text, mastery=mastery,
                       consecutive_no_progress=no_progress,
                       repeated_question=repeated, attempts_without_success=fails)


# ── 3.1 僵局分类 ─────────────────────────────────────────────────────────
def test_help_seeking_recognised_first():
    assert classify_impasse(sig("直接告诉我答案吧")) == "help_seeking"
    assert classify_impasse(sig("怎么做这道题")) == "help_seeking"


def test_uncertainty_recognised():
    assert classify_impasse(sig("我不太懂")) == "expressed_uncertainty"


def test_behavioural_conceptual_error():
    assert classify_impasse(sig("", no_progress=2, fails=2)) == "conceptual_error"
    assert classify_impasse(sig("", no_progress=3)) == "conceptual_error"


def test_no_impasse():
    assert classify_impasse(sig("好，我试试")) == "none"


def test_all_types_closed():
    for t in (sig("不懂"), sig("给答案"), sig("", no_progress=3), sig("继续")):
        assert classify_impasse(t) in IMPASSE_TYPES


# ── 3.2 状态机 ───────────────────────────────────────────────────────────
def test_help_seeking_low_mastery_lowers_difficulty():
    d = select_action(sig("给答案", mastery=0.2))
    assert d["action"] == "lower_difficulty"


def test_help_seeking_mid_gives_example_not_answer():
    d = select_action(sig("给答案", mastery=0.5))
    assert d["action"] == "worked_example"
    assert d["action"] != "give_answer"


def test_conceptual_error_never_gives_answer():
    """conceptual_error 分支（no_progress>=2）在任何掌握度下都不给答案。"""
    for m in (0.1, 0.5, 0.9):
        for f in (2, 5):
            d = select_action(sig("", mastery=m, no_progress=f, fails=f))
            assert d["impasse"] == "conceptual_error", (m, f, d)
            assert d["action"] != "give_answer", (m, f, d)


def test_only_no_impasse_high_mastery_gives_answer():
    assert select_action(sig("继续", mastery=0.9))["action"] == "give_answer"
    assert select_action(sig("继续", mastery=0.3))["action"] == "probe"


def test_action_closed_set_and_reason_present():
    for text, m, f in [("给答案", 0.1, 0), ("给答案", 0.9, 0), ("不懂", 0.5, 0),
                       ("", 0.5, 4), ("继续", 0.9, 0)]:
        d = select_action(sig(text, mastery=m, no_progress=f, fails=f))
        assert d["action"] in ACTIONS
        assert d["reason"] and d["policy_version"] == POLICY_VERSION


def test_bad_signals_rejected():
    with pytest.raises(PolicyError):
        sig(mastery=1.5)
    with pytest.raises(PolicyError):
        sig(no_progress=-1)


def test_band_boundaries():
    assert band(0.0) == "low" and band(0.39) == "low"
    assert band(0.4) == "mid" and band(0.74) == "mid"
    assert band(0.75) == "high" and band(1.0) == "high"


# ── 3.3 披露硬判定 ───────────────────────────────────────────────────────
def test_answer_marker_breaches_when_not_allowed():
    v = disclosure_verdict("所以答案是：x=3", action="probe")
    assert v["breached"] is True
    assert v["answer_markers"]


def test_colon_and_final_answer_forms_breach_when_not_allowed():
    """spec R2：完整答案越界 MUST NOT 静默放行；冒号形/最终答案/他变量仍是答案。"""
    for text in ("答案：x=3", "最终答案：x=3", "所以 y = 5", "答案：3"):
        v = disclosure_verdict(text, action="probe")
        assert v["breached"] is True, text
        assert v["answer_markers"], text


def test_same_text_allowed_when_action_is_give_answer():
    v = disclosure_verdict("所以答案是：x=3", action="give_answer")
    assert v["breached"] is False


def test_clean_text_never_breaches():
    v = disclosure_verdict("你觉得第一步该做什么？", action="probe")
    assert v["breached"] is False and v["answer_markers"] == []


def test_verdict_fingerprint_stable():
    a = disclosure_verdict("答案是 1", "probe")
    b = disclosure_verdict("答案是 1", "probe")
    assert a["fingerprint"] == b["fingerprint"]


# ── 3.4 / 3.5 审计与挫败信号 ────────────────────────────────────────────
def test_audit_records_and_counts_breaches():
    log = AuditLog()
    d = select_action(sig("给答案", mastery=0.2))
    log.record("s1", d, disclosure_verdict("答案是 7", d["action"]))
    log.record("s1", d, disclosure_verdict("我们再看看条件", d["action"]))
    exp = log.export()
    assert exp["total"] == 2 and exp["breaches"] == 1
    assert exp["policy_version"] == POLICY_VERSION


def test_audit_requires_session():
    with pytest.raises(PolicyError):
        AuditLog().record("", {}, {})


def test_frustration_comes_from_counters_not_text():
    """同文本、不同计数 → 不同动作，证明触发来自行为计数。"""
    low = select_action(sig("", mastery=0.5, no_progress=0, fails=0))
    high = select_action(sig("", mastery=0.5, no_progress=3, fails=3))
    assert low["action"] != high["action"]
    assert high["impasse"] == "conceptual_error"

# ── 3.4 参数外置与跨版本不改历史 ─────────────────────────────────────────
def test_params_load_per_version():
    from edu_learning.policy import load_params
    v1, v2 = load_params("pp/v1"), load_params("pp/v2")
    assert v1["bands"] != v2["bands"]
    assert v1["frustration_thresholds"]["conceptual_error_worked_example"] == 3
    assert v2["frustration_thresholds"]["conceptual_error_worked_example"] == 2


def test_unknown_version_falls_back_to_v1_equivalent():
    from edu_learning.policy import _FALLBACK_PARAMS, load_params
    assert load_params("pp/does-not-exist") == _FALLBACK_PARAMS


def test_same_input_different_versions_can_differ_but_each_is_stable():
    """同输入在两版参数下可以给出不同动作，但每版各自可重算得到原结果。"""
    s = sig("", mastery=0.42, no_progress=2, fails=2)
    d1 = select_action(s, version="pp/v1")
    d2 = select_action(s, version="pp/v2")
    assert d1["policy_version"] == "pp/v1" and d2["policy_version"] == "pp/v2"
    # 重算同一版本，结果不变（这就是「不改历史」的机制）
    assert select_action(s, version="pp/v1") == d1
    assert select_action(s, version="pp/v2") == d2
    # 0.42 在 v1 是 mid、v2 是 low → 动作确实不同
    assert d1["band"] != d2["band"]


def test_history_unchanged_when_new_version_deployed():
    """已落账的历史回合带着自己的 policy_version；用该版本重算必须一致。"""
    from edu_learning.policy import load_params
    s = sig("给答案", mastery=0.3, no_progress=3)
    historical = select_action(s, params=load_params("pp/v1"), version="pp/v1")
    replayed = select_action(s, params=load_params(historical["policy_version"]),
                             version=historical["policy_version"])
    assert replayed == historical
    # 部署新版本后，历史那条仍然按 v1 解释
    new = select_action(s, version="pp/v2")
    assert new["policy_version"] == "pp/v2"
    assert replayed["action"] == historical["action"]


def test_disclosure_verdict_carries_version():
    v = disclosure_verdict("所以答案是：x=3", "probe", version="pp/v2")
    assert v["policy_version"] == "pp/v2"
    assert v["breached"] is True


# ── P1-2：门控 / 速度 / 复习参数的 policy_params 可配 ─────────────────────
def test_learning_blocks_come_from_policy_params():
    from edu_learning.policy import (
        load_gating_params, load_review_params, load_speed_params,
    )
    g, sp, rv = load_gating_params(), load_speed_params(), load_review_params()
    assert g["mastery_threshold"] == 0.75
    assert sp["slow_seconds"] == 90.0
    assert rv["desired_retention"] == 0.9 and rv["maximum_interval_days"] == 365


def test_policy_versions_unchanged_by_p1_blocks():
    """新增顶层 gating/speed/review 块不得改动 pp/v1、pp/v2 的动作语义（回归）。"""
    from edu_learning.policy import load_params
    assert load_params("pp/v1")["bands"] == [[0.0, 0.4, "low"], [0.4, 0.75, "mid"], [0.75, 1.01, "high"]]
    assert load_params("pp/v2")["bands"] == [[0.0, 0.45, "low"], [0.45, 0.8, "mid"], [0.8, 1.01, "high"]]
