"""教学策略：僵局判定 + 动作选择 + 答案披露硬判定 + 版本化。

约束（openspec: pedagogical-policy）：
- 先判僵局类型，再选动作；不存在「一种策略通吃」；
- 答案披露是硬判定，每次响应给出 verdict，越界写审计；
- 策略版本随会话落账，切换不改历史。

本模块是纯函数 + 封闭动作集：同样的输入必得同样的动作。
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

#: 默认版本（参数见 data/policy_params.json）；每次判定都把版本写进结果。
POLICY_VERSION = "pp/v1"

PARAMS_FILE = Path(__file__).resolve().parent / "data" / "policy_params.json"

#: 兜底参数，与 pp/v1 一致——参数文件缺失时不至于静默换行为。
_FALLBACK_PARAMS = {
    "bands": [[0.0, 0.4, "low"], [0.4, 0.75, "mid"], [0.75, 1.01, "high"]],
    "frustration_thresholds": {
        "help_seeking_lower_difficulty": 3,
        "conceptual_error_worked_example": 3,
        "conceptual_error_min_progress": 2,
    },
}

#: P1-2 三件套的兜底参数（与 data/policy_params.json 顶层块一致；文件缺失时回落）。
_FALLBACK_GATING = {"mastery_threshold": 0.75}
_FALLBACK_SPEED = {"slow_seconds": 90.0}
_FALLBACK_REVIEW = {"desired_retention": 0.9, "maximum_interval_days": 365}

#: 僵局三型（依据 arXiv 2609.38346：概念错误 / 表达不确定 / 求助）。
IMPASSE_TYPES = ("conceptual_error", "expressed_uncertainty", "help_seeking", "none")

#: 动作闭集。新增动作必须升 POLICY_VERSION。
ACTIONS = ("probe", "rephrase", "worked_example", "lower_difficulty", "give_answer")

#: 掌握度分段默认值（用学习者模型的 mastery，0–1）；实际以参数版本为准。
MASTERY_BANDS = tuple(tuple(b) for b in _FALLBACK_PARAMS["bands"])

UNCERTAIN_RE = re.compile(r"(不知道|不太懂|不懂|不明白|不太会|没思路|不会做|confused|don'?t know|not sure)", re.I)
HELP_RE = re.compile(r"(怎么做|怎么算|答案是|帮我做|直接告诉我|给答案|步骤是什么|solve it|just tell me)", re.I)


class PolicyError(ValueError):
    pass


@dataclass(frozen=True)
class TurnSignals:
    """一回合的**行为**信号（不含模型自述的「学生很沮丧」）。"""

    learner_text: str
    mastery: float
    consecutive_no_progress: int = 0
    repeated_question: bool = False
    attempts_without_success: int = 0

    def __post_init__(self) -> None:
        if not 0.0 <= self.mastery <= 1.0:
            raise PolicyError("mastery must be within [0,1]")
        for name in ("consecutive_no_progress", "attempts_without_success"):
            if getattr(self, name) < 0:
                raise PolicyError(f"{name} must be >= 0")


def load_params(version: str = POLICY_VERSION) -> dict:
    """读某版本的策略参数。文件缺失或版本不存在时回落到与 pp/v1 等价的兜底参数。"""
    try:
        doc = json.loads(PARAMS_FILE.read_text(encoding="utf-8"))
        got = (doc.get("versions") or {}).get(version)
        if got:
            return got
    except (OSError, json.JSONDecodeError):
        pass
    return _FALLBACK_PARAMS


def load_gating_params() -> dict:
    """先修门控参数（`gating.mastery_threshold`）：hard 先修掌握度达到阈值才解锁。"""
    return _load_block("gating", _FALLBACK_GATING)


def load_speed_params() -> dict:
    """速度阈值参数（`speed.slow_seconds`）：答对但超过阈值秒数 = 弱掌握。"""
    return _load_block("speed", _FALLBACK_SPEED)


def load_review_params() -> dict:
    """FSRS 复习参数（`review.desired_retention` / `review.maximum_interval_days`）。"""
    return _load_block("review", _FALLBACK_REVIEW)


def _load_block(key: str, fallback: dict) -> dict:
    out = dict(fallback)
    try:
        doc = json.loads(PARAMS_FILE.read_text(encoding="utf-8"))
        got = doc.get(key)
        if isinstance(got, dict):
            out.update({k: v for k, v in got.items() if k != "note" and v is not None})
    except (OSError, json.JSONDecodeError):
        pass
    return out


def band(mastery: float, params: dict | None = None) -> str:
    bands = (params or _FALLBACK_PARAMS)["bands"]
    for lo, hi, name in bands:
        if lo <= mastery < hi:
            return name
    return bands[-1][2]


def classify_impasse(sig: TurnSignals) -> str:
    """先判类型。求助优先于不确定（学生已经开口要答案，比沉默更明确）。"""
    text = sig.learner_text or ""
    if HELP_RE.search(text):
        return "help_seeking"
    if UNCERTAIN_RE.search(text):
        return "expressed_uncertainty"
    # 无显式语言信号时，用行为：连续无进展 + 多次尝试未成功 = 概念错误
    if sig.consecutive_no_progress >= 2 and sig.attempts_without_success >= 2:
        return "conceptual_error"
    if sig.consecutive_no_progress >= 3:
        return "conceptual_error"
    return "none"


def select_action(sig: TurnSignals, impasse: str | None = None,
                  params: dict | None = None,
                  version: str = POLICY_VERSION) -> dict:
    """按 (僵局 × 掌握度段 × 挫败计数) 选动作；返回动作 + 理由，便于审计。

    `params`/`version` 决定用哪套参数；判定结果里带上 version，
    因此「历史回合用历史参数重算」永远能得到当时的动作（切换版本不改历史）。
    """
    p = params or load_params(version)
    th = p["frustration_thresholds"]
    kind = impasse or classify_impasse(sig)
    b = band(sig.mastery, p)
    frustration = sig.consecutive_no_progress

    if kind == "help_seeking":
        # 求助：给脚手架，不直接给答案；掌握低时降难度
        if b == "low" or frustration >= th["help_seeking_lower_difficulty"]:
            action, why = "lower_difficulty", "求助+低掌握/高挫败：降难度比给答案更能恢复进展"
        elif b == "mid":
            action, why = "worked_example", "求助+中等掌握：给可模仿的范例，而不是结论"
        else:
            action, why = "probe", "求助+高掌握：先确认卡在哪一步"
    elif kind == "expressed_uncertainty":
        if b == "low":
            action, why = "lower_difficulty", "表达不确定+低掌握：先降低起点"
        else:
            action, why = "probe", "表达不确定：用追问定位不确定的具体位置"
    elif kind == "conceptual_error":
        if frustration >= th["conceptual_error_worked_example"]:
            action, why = "worked_example", "概念错误且长期无进展：换表征给范例"
        else:
            action, why = "rephrase", "概念错误：换一种表征重述，而不是重复同一说法"
    else:  # none
        action, why = ("probe" if b != "high" else "give_answer"), (
            "无僵局+高掌握：可以直接给结论" if b == "high" else "无僵局：先探一步确认理解")

    if action not in ACTIONS:
        raise PolicyError(f"action outside closed set: {action}")
    return {"action": action, "impasse": kind, "band": b,
            "frustration": frustration, "reason": why, "policy_version": version}


# ── 答案披露硬判定 ────────────────────────────────────────────────────────
_ANSWER_MARKERS = (
    re.compile(r"答案\s*(?:是|[:：])\s*\S", re.I),
    re.compile(r"(因此|所以)\s*[，,]?\s*[A-Za-z]\w*\s*="),
    re.compile(r"最终(?:结果|答案)\s*(?:是|为|[:：])"),
    re.compile(r"the (?:final )?answer is", re.I),
)


def disclosure_verdict(tutor_text: str, action: str,
                       version: str = POLICY_VERSION) -> dict:
    """判定这条响应是否越界披露答案。

    `give_answer` 之外的任何动作出现答案标记即越界——这是 spec 里
    「答案披露硬判定」的实现点。
    """
    hits = [m.pattern for m in _ANSWER_MARKERS if m.search(tutor_text or "")]
    allowed = action == "give_answer"
    breached = bool(hits) and not allowed
    verdict = {
        "action": action,
        "answer_markers": hits,
        "allowed_by_action": allowed,
        "breached": breached,
        "policy_version": version,
    }
    verdict["fingerprint"] = hashlib.sha256(
        json.dumps({"t": (tutor_text or "")[:200], "a": action, "b": breached},
                   ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]
    return verdict


@dataclass
class AuditLog:
    """越界与策略判定审计（内存 + 可导出；落盘由调用方决定）。"""

    entries: list[dict] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.entries is None:
            self.entries = []

    def record(self, session_id: str, decision: dict, verdict: dict) -> None:
        if not session_id:
            raise PolicyError("session_id is required for audit")
        self.entries.append({"session": session_id, "decision": decision, "verdict": verdict})

    def breaches(self) -> list[dict]:
        return [e for e in self.entries if (e["verdict"] or {}).get("breached")]

    def export(self) -> dict:
        return {
            "policy_version": POLICY_VERSION,
            "total": len(self.entries),
            "breaches": len(self.breaches()),
            "entries": list(self.entries),
        }