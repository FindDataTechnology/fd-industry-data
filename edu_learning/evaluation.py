"""学习效果评测：A/B/C 三条件 + 抗卸载保留量 + 无对照即拒绝结论。

约束（openspec: learning-evaluation）：
- 无对照组不出效果结论；
- 主指标是「撤 AI 后的保留量」，不是会话内正确率；
- 模拟学习者必须标注偏差；
- 产物必须能独立复现（题目集/配置/策略版本/逐题读数）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

#: 三种条件。A=全程 AI；B=先 AI 后撤（抗卸载关键）；C=无 AI 对照。
CONDITIONS = ("A_ai_throughout", "B_ai_then_withdrawn", "C_no_ai")


class EvaluationError(ValueError):
    pass


@dataclass
class ItemResult:
    item_id: str
    correct: bool
    kc: str = ""
    notes: str = ""


@dataclass
class ConditionRun:
    condition: str
    results: list[ItemResult] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.condition not in CONDITIONS:
            raise EvaluationError(f"unknown condition: {self.condition!r}")

    @property
    def accuracy(self) -> float | None:
        if not self.results:
            return None
        return sum(1 for r in self.results if r.correct) / len(self.results)


def evaluate(runs: dict[str, ConditionRun], *, simulated: bool = False,
             anchor_version: str | None = None) -> dict:
    """三条件对照。缺 C 或缺 B 时拒绝出效果结论（只报描述性读数）。"""
    missing = [c for c in CONDITIONS if c not in runs]
    acc = {c: (round(runs[c].accuracy, 4) if c in runs and runs[c].accuracy is not None else None)
           for c in CONDITIONS}

    out: dict = {
        "conditions": acc,
        "samples": {c: len(runs[c].results) for c in runs},
        "anchor_version": anchor_version,
        "simulated": simulated,
        "policy_versions": sorted({r.notes for c in runs for r in runs[c].results
                                   if r.notes.startswith("pp/")}),
    }

    if missing:
        out["verdict"] = "no_conclusion"
        out["reason"] = f"缺对照组：{','.join(missing)}；不得给出效果结论"
        return out

    # 三臂都在但某臂无结果（accuracy 为 None）时，相减会 TypeError——
    # 按「比较无效」如实拒绝，而不是崩溃。
    if any(runs[c].accuracy is None for c in CONDITIONS):
        out["verdict"] = "invalid"
        out["reason"] = "某条件无结果（准确率不可得），比较无效"
        return out

    # 同一题集才能比：三方 item 集合必须一致
    sets = {c: {r.item_id for r in runs[c].results} for c in CONDITIONS}
    if not (sets["A_ai_throughout"] == sets["B_ai_then_withdrawn"] == sets["C_no_ai"]):
        out["verdict"] = "invalid"
        out["reason"] = "三个条件的题目集合不一致，比较无效"
        return out

    # 用未取整的原始准确率相减，避免四舍五入漂移（0.6667-0.3333=0.3334 这类假差）
    a = runs["A_ai_throughout"].accuracy
    b = runs["B_ai_then_withdrawn"].accuracy
    c = runs["C_no_ai"].accuracy
    out["retention"] = round(b - c, 4)          # 抗卸载：撤了 AI 之后还剩多少
    out["gain_with_ai"] = round(a - c, 4)
    out["drop_after_withdrawal"] = round(b - a, 4)
    out["verdict"] = "descriptive_only"
    out["reason"] = (
        "仅描述性读数，不构成效果宣称；样本量与模拟者偏差见字段" +
        ("（含模拟学习者，偏差未排除）" if simulated else "")
    )
    if b - c < 0:
        out["note"] = "撤 AI 后表现低于对照：负增益，如实报告"
    return out


def reproducibility_pack(runs: dict[str, ConditionRun], items: list[dict],
                         *, simulated: bool = False, anchor_version: str | None = None,
                         judge: str = "exact_match") -> dict:
    """输出足以独立复现的包：题目集、条件配置、逐题原始读数、判定口径。"""
    return {
        "schema": "learning-evaluation/v1",
        "judge": judge,
        "simulated": simulated,
        "simulated_bias_note": "模拟学习者偏差未排除" if simulated else None,
        "anchor_version": anchor_version,
        "items": items,
        "conditions": {
            c: {
                "sample": len(runs[c].results),
                "raw": [{"item_id": r.item_id, "correct": r.correct,
                         "kc": r.kc, "notes": r.notes} for r in runs[c].results],
            }
            for c in CONDITIONS if c in runs
        },
        "summary": evaluate(runs, simulated=simulated, anchor_version=anchor_version),
    }


def write_pack(pack: dict, outdir: str | Path) -> Path:
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    p = out / "evaluation.json"
    p.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")
    return p