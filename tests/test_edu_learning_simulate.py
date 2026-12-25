"""合成学习者闭环的契约测试（tasks 5.3）。"""
from __future__ import annotations

import pytest

from edu_learning.graph import load_graph
from edu_learning.simulate import (
    ACTION_EFFECT, DURABLE_EFFECT, SyntheticLearner, always_answer,
    closed_loop_report, learn_sequence, measure,
)

ITEMS = [{"kc": "alg.factor"}, {"kc": "lim.intro"}]


def test_learner_is_deterministic_per_seed():
    a = SyntheticLearner("L1", seed=5)
    b = SyntheticLearner("L1", seed=5)
    seq_a = [a.attempt("alg.factor") for _ in range(20)]
    seq_b = [b.attempt("alg.factor") for _ in range(20)]
    assert seq_a == seq_b


def test_different_learners_diverge():
    a = SyntheticLearner("L1", seed=5)
    b = SyntheticLearner("L2", seed=5)
    assert [a.attempt("alg.factor") for _ in range(30)] != \
           [b.attempt("alg.factor") for _ in range(30)]


def test_give_answer_gives_no_durable_gain():
    assert DURABLE_EFFECT["give_answer"] == 0.0
    for action in ("probe", "rephrase", "worked_example", "lower_difficulty"):
        assert DURABLE_EFFECT[action] > 0


def test_give_answer_has_biggest_immediate_but_no_durable_effect():
    assert ACTION_EFFECT["give_answer"] == max(ACTION_EFFECT.values())
    assert DURABLE_EFFECT["give_answer"] == min(DURABLE_EFFECT.values())


def test_learning_sequence_increases_mastery():
    L = SyntheticLearner("L1", seed=3)
    before = sum(L.mastery_of(i["kc"]) for i in ITEMS) / len(ITEMS)
    learn_sequence(L, ITEMS, rounds=3)
    after = sum(L.mastery_of(i["kc"]) for i in ITEMS) / len(ITEMS)
    assert after > before


def test_strategy_measurement_discriminates_good_from_bad():
    """核心判据：测量必须能分辨「有策略」与「无脑给答案」。"""
    rep = measure(ITEMS, versions=("pp/v1",), rounds=3, learners=30,
                  extra_policies={"give_answer_always": always_answer})
    good = rep["per_version_mean"]["pp/v1"]
    bad = rep["per_version_mean"]["give_answer_always"]
    assert good > bad, f"strategy must beat always-answer: {good} vs {bad}"


def test_measurement_reports_mix_and_dispersion():
    rep = measure(ITEMS, versions=("pp/v1",), rounds=2, learners=10)
    assert "action_mix" in rep and "per_version_stdev" in rep
    assert rep["per_version_stdev"]["pp/v1"] >= 0
    assert set(rep["action_mix"]["pp/v1"]) <= set(ACTION_EFFECT)


def test_closed_loop_report_is_deterministic_and_self_labelled():
    a = closed_loop_report(rounds=2, learners=10)
    b = closed_loop_report(rounds=2, learners=10)
    assert a["per_version_mean"] == b["per_version_mean"]
    assert a["deterministic"] is True
    assert "不代表真人学习效果" in a["measurement"]
    assert "不得用于对外效果宣称" in a["measurement"]
    assert a["kc_count"] >= 30 and a["error_count"] >= 10


def test_report_covers_whole_graph():
    rep = closed_loop_report(rounds=1, learners=5)
    graph = load_graph()
    assert rep["items"] == len(graph["knowledge_points"])


def test_mastery_capped():
    L = SyntheticLearner("L1", seed=1)
    for _ in range(200):
        L.apply_lesson("alg.factor", "worked_example", durable=True)
    assert L.mastery_of("alg.factor") <= L.cap


def test_learn_sequence_records_action_counts():
    L = SyntheticLearner("L1", seed=9)
    learn_sequence(L, ITEMS, rounds=3)
    assert sum(L.action_counts.values()) > 0
    assert set(L.action_counts) <= set(ACTION_EFFECT)

def test_closed_loop_report_measures_both_policy_versions():
    """报告声称 pp/v1 vs pp/v2 对照，就必须真的测两版。"""
    rep = closed_loop_report(rounds=1, learners=3)
    assert {"pp/v1", "pp/v2"} <= set(rep["per_version_mean"])


def test_legacy_pp_v1_reading_does_not_regress():
    """P1-2 验收：旧 pp/v1 读数不回退（回归基线：38 点图、40 学习者、3 轮）。"""
    import json

    from edu_learning.graph import DATA
    legacy = json.loads((DATA / "limits_graph.json").read_text(encoding="utf-8"))
    items = [{"kc": k["id"]} for k in legacy["knowledge_points"]]
    assert len(items) == 38
    rep = measure(items, versions=("pp/v1", "pp/v2"), rounds=3, learners=40,
                  extra_policies={"give_answer_always": always_answer})
    assert rep["per_version_mean"]["pp/v1"] == pytest.approx(0.4683, abs=1e-4)
    assert rep["per_version_mean"]["give_answer_always"] == pytest.approx(0.4045, abs=1e-4)
    assert rep["per_version_mean"]["pp/v1"] > rep["per_version_mean"]["give_answer_always"]
