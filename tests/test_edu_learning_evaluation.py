"""评测协议契约测试（tasks 4.x）。"""
from __future__ import annotations

import json

from edu_learning.evaluation import (
    CONDITIONS, ConditionRun, ItemResult, evaluate, reproducibility_pack,
)

ITEMS = [{"id": "i1", "kc": "kc.a"}, {"id": "i2", "kc": "kc.a"}, {"id": "i3", "kc": "kc.b"}]


def run(cond, corrects, notes="pp/v1"):
    return ConditionRun(cond, [ItemResult(f"i{n+1}", c, "kc.a", notes)
                               for n, c in enumerate(corrects)])


# ── 4.2 无对照拒绝结论 ───────────────────────────────────────────────────
def test_missing_control_refuses_conclusion():
    out = evaluate({"A_ai_throughout": run("A_ai_throughout", [True, True, True])})
    assert out["verdict"] == "no_conclusion"
    assert "C_no_ai" in out["reason"]


def test_missing_withdrawal_arm_also_refuses():
    out = evaluate({"A_ai_throughout": run("A_ai_throughout", [True, True, True]),
                    "C_no_ai": run("C_no_ai", [False, False, False])})
    assert out["verdict"] == "no_conclusion"
    assert "B_ai_then_withdrawn" in out["reason"]


# ── 4.1 三条件与保留量 ───────────────────────────────────────────────────
def test_retention_and_gain_computed():
    runs = {
        "A_ai_throughout": run("A_ai_throughout", [True, True, True]),
        "B_ai_then_withdrawn": run("B_ai_then_withdrawn", [True, True, False]),
        "C_no_ai": run("C_no_ai", [False, True, False]),
    }
    out = evaluate(runs)
    assert out["verdict"] == "descriptive_only"
    assert out["retention"] == round(2 / 3 - 1 / 3, 4)
    assert out["gain_with_ai"] == round(1.0 - 1 / 3, 4)
    assert out["drop_after_withdrawal"] == round(2 / 3 - 1.0, 4)


def test_negative_retention_reported_honestly():
    runs = {
        "A_ai_throughout": run("A_ai_throughout", [True, True, True]),
        "B_ai_then_withdrawn": run("B_ai_then_withdrawn", [False, False, False]),
        "C_no_ai": run("C_no_ai", [True, True, True]),
    }
    out = evaluate(runs)
    assert out["retention"] < 0
    assert "负增益" in out["note"]


def test_mismatched_item_sets_invalid():
    runs = {
        "A_ai_throughout": run("A_ai_throughout", [True, True, True]),
        "B_ai_then_withdrawn": run("B_ai_then_withdrawn", [True, True]),
        "C_no_ai": run("C_no_ai", [True, True, True]),
    }
    out = evaluate(runs)
    assert out["verdict"] == "invalid"


# ── 4.3 可复现 ───────────────────────────────────────────────────────────
def test_pack_contains_everything_needed(tmp_path):
    runs = {
        "A_ai_throughout": run("A_ai_throughout", [True, True, True]),
        "B_ai_then_withdrawn": run("B_ai_then_withdrawn", [True, False, True]),
        "C_no_ai": run("C_no_ai", [False, False, True]),
    }
    pack = reproducibility_pack(runs, ITEMS, anchor_version="anchor-v1")
    assert pack["schema"] == "learning-evaluation/v1"
    assert pack["anchor_version"] == "anchor-v1"
    assert len(pack["items"]) == 3
    assert all("raw" in pack["conditions"][c] for c in CONDITIONS if c in runs)
    assert "pp/v1" in pack["summary"]["policy_versions"]
    s = json.dumps(pack)
    assert len(s) > 200


# ── 4.4 模拟学习者必须标注 ───────────────────────────────────────────────
def test_simulated_flagged_in_summary_and_pack():
    runs = {
        "A_ai_throughout": run("A_ai_throughout", [True, True, True]),
        "B_ai_then_withdrawn": run("B_ai_then_withdrawn", [False, False, False]),
        "C_no_ai": run("C_no_ai", [False, False, False]),
    }
    out = evaluate(runs, simulated=True)
    assert "模拟学习者" in out["reason"]
    pack = reproducibility_pack(runs, ITEMS, simulated=True)
    assert pack["simulated"] is True
    assert "偏差未排除" in pack["simulated_bias_note"]


def test_real_run_has_no_bias_note():
    runs = {
        "A_ai_throughout": run("A_ai_throughout", [True]),
        "B_ai_then_withdrawn": run("B_ai_then_withdrawn", [True]),
        "C_no_ai": run("C_no_ai", [False]),
    }
    pack = reproducibility_pack(runs, ITEMS)
    assert pack["simulated"] is False
    assert pack["simulated_bias_note"] is None

def test_empty_but_present_arms_is_invalid_not_crash():
    """三臂都在但无结果：须如实判 invalid，不得 TypeError 崩溃。"""
    out = evaluate({c: ConditionRun(c) for c in CONDITIONS})
    assert out["verdict"] == "invalid"
    assert "retention" not in out
