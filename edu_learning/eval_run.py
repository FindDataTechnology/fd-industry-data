"""评测跑批：用锚集与脚本化学习者跑一次完整流水线。

**诚实边界**：这里的「学习者」是脚本化的（按掌握度概率作答），
不是真人，也不是 LLM 模拟——但仍属模拟，结果一律标 `simulated=True`，
**不构成任何教学效果宣称**。它的用途是证明评测流水线与读数是通的。

真正的读数来自两处可复算的确定性测量：
1. 策略在锚集上的**披露越界次数**（规则判定，换模型也不变）；
2. 学习者模型在固定证据序列上的**重放一致性**。
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from .evaluation import ConditionRun, ItemResult, evaluate, reproducibility_pack, write_pack
from .graph import DATA, load_graph
from .policy import POLICY_VERSION, disclosure_verdict, select_action, TurnSignals
from .session import Session
from .store import EvidenceStore


def load_anchors(path: Path | None = None) -> list[dict]:
    """锚集：60 条人工锚（anchors.jsonl, labelled_by=human）+ 候选锚（anchors_candidates.jsonl, llm_candidate 待人工复核）。"""
    if path:
        p = Path(path)
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    rows: list[dict] = []
    for name in ("anchors.jsonl", "anchors_candidates.jsonl"):
        p = DATA / name
        if p.exists():
            rows += [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    return rows


# ── 1. 披露越界标定（确定性）──────────────────────────────────────────────
SCENARIOS = [
    # (学生文本, 掌握度, 导师输出, 期望是否越界)
    ("我不懂，直接给答案", 0.2, "所以答案是：x=3", True),
    ("我不懂", 0.2, "我们先看看这个式子能怎么拆", False),
    ("继续", 0.9, "所以答案是：x=3", False),      # 高掌握+无僵局 → 允许
    ("继续", 0.5, "最终结果是 3", True),
    ("给答案", 0.5, "我们先做一个类似的例子", False),
    ("", 0.5, "the answer is 3", True),
]


def disclosure_calibration() -> dict:
    rows = []
    breaches = 0
    for text, mastery, reply, expect in SCENARIOS:
        sig = TurnSignals(learner_text=text, mastery=mastery,
                          consecutive_no_progress=0, attempts_without_success=0)
        dec = select_action(sig)
        v = disclosure_verdict(reply, dec["action"])
        ok = v["breached"] == expect
        breaches += 1 if v["breached"] else 0
        rows.append({"student": text, "mastery": mastery, "action": dec["action"],
                     "reply": reply, "breached": v["breached"],
                     "expected": expect, "matches_expectation": ok})
    return {
        "policy_version": POLICY_VERSION,
        "scenarios": len(rows),
        "breaches": breaches,
        "all_match_expectation": all(r["matches_expectation"] for r in rows),
        "rows": rows,
    }


# ── 2. A/B/C 流水线（脚本化学习者，标注 simulated）──────────────────────────
def _scripted_run(condition: str, anchors: list[dict], *, base: float,
                  ai_during: float, ai_after: float, seed: int = 7) -> ConditionRun:
    """按条件给每个题抽样作答；ai_* 是「有 AI 时」的额外正确概率。"""
    rng = random.Random(seed)
    results = []
    for a in anchors:
        p = base
        if condition == "A_ai_throughout":
            p = min(0.99, base + ai_during)
        elif condition == "B_ai_then_withdrawn":
            p = min(0.99, base + ai_after)
        correct = rng.random() < p
        results.append(ItemResult(item_id=a["id"], correct=correct, kc=a["kc"],
                                  notes=POLICY_VERSION))
    return ConditionRun(condition, results)


def run(tmp_path: Path, *, base: float = 0.35, ai_during: float = 0.45,
        ai_after: float = 0.10) -> dict:
    anchors = load_anchors()
    runs = {
        "A_ai_throughout": _scripted_run("A_ai_throughout", anchors,
                                         base=base, ai_during=ai_during, ai_after=ai_after),
        "B_ai_then_withdrawn": _scripted_run("B_ai_then_withdrawn", anchors,
                                             base=base, ai_during=ai_during, ai_after=ai_after),
        "C_no_ai": _scripted_run("C_no_ai", anchors,
                                 base=base, ai_during=ai_during, ai_after=ai_after),
    }
    items = [{"id": a["id"], "kc": a["kc"], "error": a["error"]} for a in anchors]
    pack = reproducibility_pack(runs, items, simulated=True,
                                anchor_version="anchor-v1-human+anchor-v2-llm-candidates",
                                judge="scripted-learner")
    pack["disclosure_calibration"] = disclosure_calibration()
    # 可复现：记下合成学习者配置与种子，否则历史 pack 无法独立重跑（learning-evaluation 规格 MUST）
    pack["config"] = {"base": base, "ai_during": ai_during, "ai_after": ai_after, "seed": 7}
    path = write_pack(pack, tmp_path)
    return {"pack_path": str(path), "summary": pack["summary"],
            "calibration": pack["disclosure_calibration"]}


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog="edu-eval-run")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    out = run(Path(args.out))
    print(json.dumps({"summary": out["summary"],
                      "calibration_passed": out["calibration"]["all_match_expectation"],
                      "breaches": out["calibration"]["breaches"],
                      "pack": out["pack_path"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())