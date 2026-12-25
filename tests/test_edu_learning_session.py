"""端到端最小闭环测试（tasks 5.1）。"""
from __future__ import annotations

from edu_learning.session import Session
from edu_learning.store import EvidenceStore

KC = "lim.intro"  # 根知识点（无 hard 先修）；P1-2 后 alg.factor 需先掌握 lim.laws_product


def mk(tmp_path):
    return Session(session_id="s1", learner_id="L1",
                   store=EvidenceStore(tmp_path / "ev.jsonl"))


def test_session_records_decision_verdict_and_evidence(tmp_path):
    s = mk(tmp_path)
    # 第一回合：学生求助，低掌握 → 降难度，不给答案
    d1 = s.plan("直接告诉我答案", KC)
    assert d1["action"] in ("lower_difficulty", "worked_example")
    r1 = s.complete("直接告诉我答案", KC, "我们先看看这个式子能怎么拆", d1, correct=False)
    assert r1.verdict["breached"] is False

    # 第二回合：导师越界给了答案 → 审计应记 breach
    d2 = s.plan("嗯", KC)
    r2 = s.complete("嗯", KC, "所以答案是：x=3", d2, correct=True)
    assert r2.verdict["breached"] is True

    exp = s.export()
    assert exp["audit"]["total"] == 2
    assert exp["audit"]["breaches"] == 1
    assert exp["policy_versions"]


def test_mastery_moves_with_attempts(tmp_path):
    s = mk(tmp_path)
    before = s.store.state("L1").get(KC).mastery if s.store.state("L1") else 0.5
    for i in range(4):
        s.complete("继续", KC, "我们再看一步", correct=True)
    after = s.store.state("L1")[KC].mastery
    assert after > before


def test_replay_of_session_is_identical(tmp_path):
    s = mk(tmp_path)
    s.complete("不懂", KC, "先看看条件", correct=False)
    s.complete("懂了", KC, "很好", correct=True)
    a = s.export()
    b = s.export()
    assert a == b
    # 证据库重放一致
    assert s.store.export("L1") == s.store.export("L1")


def test_session_requires_ids(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        Session(session_id="", learner_id="L1", store=EvidenceStore(tmp_path / "x.jsonl"))
    with pytest.raises(ValueError):
        Session(session_id="s", learner_id="", store=EvidenceStore(tmp_path / "x.jsonl"))


def test_progress_resets_on_success(tmp_path):
    s = mk(tmp_path)
    for _ in range(3):
        s.complete("嗯", KC, "再试试", correct=False)
    assert s._no_progress == 3
    s.complete("好", KC, "对", correct=True)
    assert s._no_progress == 0 and s._fails == 0

def test_export_includes_policy_params_snapshot(tmp_path):
    """会话导出须带策略版本 + 参数快照（能重算历史决策），不止版本号。"""
    s = mk(tmp_path)
    s.complete("不懂", KC, "先看看条件", correct=False)
    exp = s.export()
    assert exp["policy_versions"]
    assert set(exp["params"]) == set(exp["policy_versions"])
    assert all(isinstance(v, dict) and v for v in exp["params"].values())


def test_blocked_by_prereq_blocks_plan_and_turn(tmp_path):
    """P1-2 门控：hard 先修未掌握 → plan 返回 blocked_by_prereq；complete 抛 PrereqBlocked。"""
    import pytest
    from edu_learning.session import PrereqBlocked
    s = mk(tmp_path)
    d = s.plan("我不懂", "alg.factor")
    assert d["action"] is None
    assert d["blocked_by_prereq"] == ["lim.laws_product"]
    assert d["gate"]["open"] is False and d["gate"]["missing"][0]["id"] == "lim.laws_product"
    with pytest.raises(PrereqBlocked):
        s.complete("我不懂", "alg.factor", "先看条件")


def test_mastering_hard_prereq_unlocks_kc(tmp_path):
    import time

    from edu_learning.model import Evidence
    s = mk(tmp_path)
    t = time.time()
    for i in range(3):
        s.store.append("L1", Evidence(kind="attempt", kc="lim.laws_product", correct=True,
                                      at=t + i * 0.001, source=f"q{i}"))
    d = s.plan("我不懂", "alg.factor")
    assert d["blocked_by_prereq"] == []
    assert d["action"] in ("probe", "rephrase", "worked_example", "lower_difficulty", "give_answer")


def test_soft_prereq_does_not_block(tmp_path):
    """soft 先修只作提示：门控只拦 hard 先修，soft 先修照常出现在 gate.soft_prereqs 里。"""
    s = mk(tmp_path)
    g = s._g()
    target = next(k for k in g["knowledge_points"] if any(p["kind"] == "soft" for p in k["prereqs"]))
    hard = [p["id"] for p in target["prereqs"] if p["kind"] == "hard"]
    soft = [p["id"] for p in target["prereqs"] if p["kind"] == "soft"]
    d = s.plan("我不懂", target["id"])
    assert d["blocked_by_prereq"] == hard
    assert set(d["gate"]["soft_prereqs"]) == set(soft)
    if not hard:
        assert d["action"] is not None
