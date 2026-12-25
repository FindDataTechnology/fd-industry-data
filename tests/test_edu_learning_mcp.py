"""学习 MCP 工具面契约测试（不需要真起服务，直接调工具函数）。"""
from __future__ import annotations

import os

import pytest


@pytest.fixture()
def mod(tmp_path, monkeypatch):
    monkeypatch.setenv("EDU_LEARNING_DATA", str(tmp_path))
    import importlib

    import edu_learning_mcp.server as srv
    importlib.reload(srv)
    srv._SESSIONS.clear()
    return srv


def test_graph_tool_exposes_closed_table(mod):
    g = mod.learn_graph()
    assert len(g["knowledge_points"]) >= 150
    assert len(g["errors"]) >= 10
    ids = {e["id"] for e in g["errors"]}
    assert "e.substitute_blind" in ids


def test_plan_returns_action_and_version(mod):
    d = mod.learn_plan("L1", "s1", "lim.intro", "我不懂")
    assert d["action"] in ("probe", "rephrase", "worked_example",
                           "lower_difficulty", "give_answer")
    assert d["policy_version"]
    assert d["impasse"] in ("conceptual_error", "expressed_uncertainty",
                            "help_seeking", "none")


def test_plan_rejects_unknown_kc(mod):
    assert mod.learn_plan("L1", "s1", "kc.does.not.exist")["error"] == "unknown_kc"


def test_turn_flags_disclosure_breach(mod):
    out = mod.learn_turn("L1", "s1", "lim.intro", "我不懂",
                         "所以答案是：x=3", correct=False)
    assert out["breached"] is True
    assert out["disclosure"]["policy_version"]


def test_turn_clean_text_not_breached(mod):
    out = mod.learn_turn("L1", "s1", "lim.intro", "我不懂", "我们先看看能怎么拆")
    assert out["breached"] is False


def test_attempt_writes_evidence_and_moves_mastery(mod):
    before = mod.learn_state("L1")["knowledge"].get("alg.factor", {}).get("mastery", 0.5)
    mod.learn_attempt("L1", "s1", "alg.factor", True, source="q1")
    after = mod.learn_state("L1")["knowledge"]["alg.factor"]["mastery"]
    assert after > before


def test_attempt_rejects_unknown_error_label(mod):
    out = mod.learn_attempt("L1", "s1", "alg.factor", False, error="e.made_up")
    assert out["error"] == "unknown_error_label"
    assert "e.substitute_blind" in out["allowed"]


def test_attempt_accepts_known_error_label(mod):
    assert mod.learn_attempt("L1", "s1", "alg.factor", False,
                             error="e.substitute_blind")["ok"] is True


def test_state_explain_has_provenance(mod):
    mod.learn_attempt("L1", "s1", "alg.factor", True, source="q1")
    mod.learn_attempt("L1", "s1", "alg.factor", False, source="q2")
    d = mod.learn_state("L1", "alg.factor")
    assert d["evidence_count"] == 2
    assert d["correct"] == 1
    assert d["sources"] == ["q1", "q2"]
    assert d["decay_half_life_days"] == 30.0
    assert d["rules_version"]


def test_export_then_delete_removes_everything(mod):
    mod.learn_attempt("L1", "s1", "alg.factor", True, source="q1")
    exp = mod.learn_export("L1")
    assert len(exp["evidence"]) == 1
    assert exp["state"]["alg.factor"]["evidence_count"] == 1

    out = mod.learn_delete("L1")
    assert out["deleted_rows"] == 1
    assert mod.learn_export("L1")["evidence"] == []
    assert mod.learn_state("L1")["knowledge"] == {}


def test_delete_only_affects_target(mod):
    mod.learn_attempt("L1", "s1", "alg.factor", True)
    mod.learn_attempt("L2", "s1", "alg.factor", True)
    mod.learn_delete("L1")
    assert mod.learn_export("L2")["evidence"] != []


def test_no_tool_can_write_mastery_directly(mod):
    """spec R1：工具面里不得有直接写掌握度的入口。"""
    names = {n for n in dir(mod) if n.startswith("learn_")}
    assert not any("mastery" in n or "set_" in n for n in names)


def test_sessions_are_isolated_by_learner(mod):
    mod.learn_attempt("L1", "s1", "alg.factor", True)
    assert mod.learn_state("L2")["knowledge"] == {}

def test_learn_attempt_persists_error_label(mod):
    """诊断错因必须以「错因 + 关联知识点」结构记录并可导出（learner-model R2/R4）。"""
    out = mod.learn_attempt("L1", "s1", "alg.factor", False,
                            source="q1", error="e.substitute_blind")
    assert out["ok"] is True
    exp = mod.learn_export("L1")
    assert exp["evidence"][0]["meta"]["error"] == "e.substitute_blind"


def test_colon_ids_do_not_collide_across_learners(mod):
    """含冒号的 learner/session id 不得撞车：证据须记到各自 learner 名下。"""
    mod.learn_turn("a", "b:c", "lim.intro", "不懂", "先看看条件", correct=True)
    mod.learn_turn("a:b", "c", "lim.intro", "不懂", "先看看条件", correct=True)
    assert len(mod.learn_export("a")["evidence"]) == 1
    assert len(mod.learn_export("a:b")["evidence"]) == 1


def test_state_decays_after_long_inactivity(mod):
    """learner-model「衰减可见」：长时间无证据后，查询到的掌握度按 30 天半衰期下降，
    且 explain 仍能解释来源（last_at + 半衰期）。"""
    import time

    from edu_learning.model import Evidence

    now = time.time()
    mod._store().append("L1", Evidence(
        kind="attempt", kc="alg.factor", correct=True,
        at=now - 90 * 86400, source="q0",
    ))
    mastery = mod.learn_state("L1")["knowledge"]["alg.factor"]["mastery"]
    assert 0.5 < mastery < 0.55  # 未衰减时应 ≈0.667
    d = mod.learn_state("L1", "alg.factor")
    assert d["decay_half_life_days"] == 30.0
    assert d["last_at"] < now - 89 * 86400


# ── P1-2：先修门控 / 速度阈值 / FSRS 到期队列 ──────────────────────────────
def test_graph_exposes_hard_soft_prereqs(mod):
    g = mod.learn_graph()
    kp = {k["id"]: k for k in g["knowledge_points"]}
    assert kp["alg.factor"]["prereqs"] == [{"id": "lim.laws_product", "kind": "hard"}]
    assert kp["alg.factor"]["prereq"] == ["lim.laws_product"]
    assert kp["alg.factor"]["misconception"] == "e.factor_sign"
    kinds = {p["kind"] for k in kp.values() for p in k["prereqs"]}
    assert kinds == {"hard", "soft"}


def test_plan_blocks_until_hard_prereqs_mastered(mod):
    d = mod.learn_plan("L1", "s1", "alg.factor", "我不懂")
    assert d["action"] is None
    assert d["blocked_by_prereq"] == ["lim.laws_product"]
    assert d["gate"]["open"] is False
    for i in range(2):
        mod.learn_attempt("L1", "s1", "lim.laws_product", True, source=f"pre-{i}")
    d2 = mod.learn_plan("L1", "s1", "alg.factor", "我不懂")
    assert d2["blocked_by_prereq"] == [] and d2["action"] is not None


def test_turn_blocked_before_prereq(mod):
    out = mod.learn_turn("L1", "s1", "alg.factor", "我不懂", "先看条件")
    assert out["error"] == "blocked_by_prereq"
    assert out["blocked_by_prereq"] == ["lim.laws_product"]


def test_attempt_elapsed_slow_is_weak_mastery(mod):
    fast = mod.learn_attempt("LF", "s1", "lim.intro", True, elapsed=10)
    slow = mod.learn_attempt("LS", "s1", "lim.intro", True, elapsed=200)
    assert fast["slow"] is False and slow["slow"] is True
    assert slow["mastery"] < fast["mastery"]
    exp = mod.learn_export("LS")
    assert exp["evidence"][0]["meta"]["slow"] is True
    assert exp["evidence"][0]["meta"]["elapsed"] == 200.0


def test_learn_due_returns_fsrs_queue(mod):
    import time
    now = time.time()
    mod.learn_attempt("L1", "s1", "lim.intro", True, source="q1")
    q_now = mod.learn_due("L1")
    assert q_now["due_count"] == 0 and q_now["total_cards"] == 1
    assert q_now["next_due_at"] and q_now["next_due_at"] > now
    q_later = mod.learn_due("L1", at=now + 5 * 86400)
    assert q_later["due_count"] == 1
    row = q_later["due"][0]
    assert row["kc"] == "lim.intro" and row["stability"] > 0
    assert row["overdue_days"] > 0 and 0 < row["retrievability"] < 1


def test_learn_due_empty_for_new_learner(mod):
    out = mod.learn_due("ghost")
    assert out["due_count"] == 0 and out["total_cards"] == 0 and out["due"] == []
