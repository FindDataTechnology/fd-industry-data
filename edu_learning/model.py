"""学习者模型的纯函数核心：证据 → 掌握度 → 状态。

设计约束（openspec: learner-model）：
- 掌握度只能由证据推导，不存在无证据写入；
- 同一证据序列重放必须逐字段一致（纯函数 + 显式规则版本）；
- 衰减规则显式、可复算，并能在查询里解释来源。

这里用贝叶斯式更新（Beta 分布的成功/失败计数）而不是黑箱 KT：
每个知识点记录 alpha/beta，作答一次 = 一次观测；衰减用「按天削减到先验」的
可复算规则，而不是随机漂移。
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any, Iterable

#: 规则版本：任何改变更新/衰减语义的改动都必须升版，否则重放跨版本不可比。
#: v2：答对但慢（evidence.meta.slow）按弱掌握计权（WEAK_CORRECT_WEIGHT）。
RULES_VERSION = "lm-rules/v2"

#: 先验：alpha=1, beta=1 → 掌握度起点 0.5（一无所知的诚实起点，不假设已知）。
PRIOR_ALPHA = 1.0
PRIOR_BETA = 1.0

#: 半衰期：未被观测的知识点每天向先验回落一半距离所需天数的倒数。
#: 选 30 天：与「一个月不练就明显生疏」的经验一致，且是可复算的固定值。
DECAY_HALF_LIFE_DAYS = 30.0

#: 一次正确/错误的观测强度。>1 让单次作答移动得更明显，但不超过 Beta 先验尺度太多。
OBSERVATION_WEIGHT = 1.0

#: 答对但慢（meta.slow=True）的弱掌握权重：只算 0.4 次成功观测。
#: 依据 P1-2「正确但慢 = 弱掌握」；慢的判定在写入证据时做（阈值可配 policy_params.speed）。
WEAK_CORRECT_WEIGHT = 0.4

EVIDENCE_KINDS = ("attempt", "hint", "explanation", "external_anchor")


class LearnerModelError(ValueError):
    """写入不合法（最典型：把观察写成结论）。"""


@dataclass(frozen=True)
class Evidence:
    """一次带来源的观测。没有它，任何掌握度变更都不合法。"""

    kind: str
    kc: str
    correct: bool | None
    at: float                      # epoch 秒；排序与衰减都靠它
    source: str                    # 题目 id / 锚集 id / 交互 id
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.kind not in EVIDENCE_KINDS:
            raise LearnerModelError(f"unknown evidence kind: {self.kind!r}")
        if not self.kc:
            raise LearnerModelError("evidence.kc is required")
        if not self.source:
            raise LearnerModelError("evidence.source is required")
        if self.kind == "attempt" and self.correct is None:
            raise LearnerModelError("attempt evidence needs correct=true|false")
        if not isinstance(self.at, (int, float)) or self.at <= 0:
            raise LearnerModelError("evidence.at must be a positive epoch timestamp")

    def digest(self) -> str:
        blob = json.dumps(
            {"k": self.kind, "kc": self.kc, "c": self.correct,
             "t": round(float(self.at), 6), "s": self.source},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        )
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


@dataclass
class KCState:
    alpha: float = PRIOR_ALPHA
    beta: float = PRIOR_BETA
    last_at: float | None = None
    evidence_count: int = 0

    @property
    def mastery(self) -> float:
        return self.alpha / (self.alpha + self.beta)

    def decayed(self, at: float) -> "KCState":
        """把状态按时间衰减到 at（纯函数，不改自身）。"""
        if self.last_at is None or at <= self.last_at:
            return KCState(self.alpha, self.beta, self.last_at, self.evidence_count)
        days = (at - self.last_at) / 86400.0
        keep = math.pow(0.5, days / DECAY_HALF_LIFE_DAYS)
        alpha = PRIOR_ALPHA + (self.alpha - PRIOR_ALPHA) * keep
        beta = PRIOR_BETA + (self.beta - PRIOR_BETA) * keep
        return KCState(alpha, beta, self.last_at, self.evidence_count)


def _apply_one(state: KCState, ev: Evidence) -> KCState:
    cur = state.decayed(ev.at)
    alpha, beta = cur.alpha, cur.beta
    if ev.kind == "attempt":
        if ev.correct:
            if (ev.meta or {}).get("slow"):
                alpha += OBSERVATION_WEIGHT * WEAK_CORRECT_WEIGHT
            else:
                alpha += OBSERVATION_WEIGHT
        else:
            beta += OBSERVATION_WEIGHT
    elif ev.kind == "explanation":
        # 能自己解释 = 弱正证据（权重减半，因为可能复述）。
        if ev.correct:
            alpha += OBSERVATION_WEIGHT * 0.5
    elif ev.kind == "external_anchor":
        # 人工锚定：直接按结论加权重，用于校准。
        if ev.correct:
            alpha += OBSERVATION_WEIGHT * 2
        else:
            beta += OBSERVATION_WEIGHT * 2
    # hint 只记次数，不改变掌握度（求助不是能力证据）。
    return KCState(alpha, beta, ev.at, cur.evidence_count + 1)


def replay(events: Iterable[Evidence], at: float | None = None) -> dict[str, KCState]:
    """按时间顺序重放证据；同一序列必得同一状态。"""
    states: dict[str, KCState] = {}
    ordered = sorted(events, key=lambda e: (e.at, e.digest()))
    for ev in ordered:
        states[ev.kc] = _apply_one(states.get(ev.kc, KCState()), ev)
    if at is not None:
        states = {kc: st.decayed(at) for kc, st in states.items()}
    return states


def explain(kc: str, events: Iterable[Evidence], at: float | None = None) -> dict:
    """给出某知识点掌握度的推导过程，供审计。"""
    mine = [e for e in sorted(events, key=lambda e: e.at) if e.kc == kc]
    states = replay(mine, at=at)
    st = states.get(kc, KCState())
    attempts = [e for e in mine if e.kind == "attempt"]
    return {
        "kc": kc,
        "mastery": round(st.mastery, 6),
        "alpha": round(st.alpha, 6),
        "beta": round(st.beta, 6),
        "evidence_count": st.evidence_count,
        "attempts": len(attempts),
        "correct": sum(1 for e in attempts if e.correct),
        "slow_attempts": sum(1 for e in attempts if (e.meta or {}).get("slow")),
        "weak_correct_weight": WEAK_CORRECT_WEIGHT,
        "rules_version": RULES_VERSION,
        "last_at": st.last_at,
        "decay_half_life_days": DECAY_HALF_LIFE_DAYS,
        "sources": [e.source for e in mine],
    }