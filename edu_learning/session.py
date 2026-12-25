"""教学回合：把学习者模型 + 先修门控 + 策略串成一次可回放的会话。

一个回合 = 收学生输入 → 先修门控（hard 先修未掌握 → blocked_by_prereq）→ 判僵局 →
选动作 →（调用方生成）→ 判披露 → 落证据。本模块不生成文本，只做决策与记账。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .graph import hard_prereqs, kc_index, load_graph, soft_prereqs
from .model import Evidence
from .policy import (
    POLICY_VERSION, AuditLog, TurnSignals, disclosure_verdict, load_gating_params,
    select_action,
)
from .store import EvidenceStore


class PrereqBlocked(ValueError):
    """先修未掌握：该知识点尚未解锁（learn_plan 返回 blocked_by_prereq 后不可进入回合）。"""

    def __init__(self, decision: dict):
        self.decision = decision
        super().__init__("blocked_by_prereq: " + ", ".join(decision.get("blocked_by_prereq") or []))


#: 门控比较的浮点容差：衰减把 0.75 压到 0.7499999 时不至于误判未掌握。
GATE_EPS = 1e-6


@dataclass
class TurnRecord:
    session_id: str
    learner_id: str
    learner_text: str
    decision: dict
    verdict: dict | None = None
    tutor_text: str = ""

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id, "learner_id": self.learner_id,
            "learner_text": self.learner_text, "decision": self.decision,
            "verdict": self.verdict, "tutor_text": self.tutor_text,
        }


@dataclass
class Session:
    """一次学习会话。记录每个回合的决策与披露判定，可整体导出。"""

    session_id: str
    learner_id: str
    store: EvidenceStore
    graph: dict | None = None
    audit: AuditLog = field(default_factory=AuditLog)
    turns: list[TurnRecord] = field(default_factory=list)
    _no_progress: int = 0
    _fails: int = 0

    def __post_init__(self) -> None:
        if not self.session_id or not self.learner_id:
            raise ValueError("session_id and learner_id are required")

    def _g(self) -> dict:
        return self.graph if self.graph is not None else load_graph()

    def gate(self, kc: str) -> dict:
        """先修门控：hard 先修全部达到掌握度阈值才 open；soft 只作提示。"""
        g = self._g()
        idx = kc_index(g)
        th = float(load_gating_params()["mastery_threshold"])
        if kc not in idx:
            return {"kc": kc, "open": False, "unknown_kc": True, "missing": [],
                    "threshold": th, "soft_prereqs": []}
        state = self.store.state(self.learner_id, at=_now())
        missing = []
        for pid in hard_prereqs(g, kc):
            mastery = state[pid].mastery if pid in state else 0.5
            if mastery < th - GATE_EPS:
                missing.append({"id": pid, "mastery": round(mastery, 4), "threshold": th})
        return {
            "kc": kc,
            "open": not missing,
            "missing": missing,
            "threshold": th,
            "soft_prereqs": soft_prereqs(g, kc),
        }

    def signals(self, learner_text: str, kc: str) -> TurnSignals:
        state = self.store.state(self.learner_id, at=time.time())
        mastery = state[kc].mastery if kc in state else 0.5
        return TurnSignals(
            learner_text=learner_text, mastery=mastery,
            consecutive_no_progress=self._no_progress,
            attempts_without_success=self._fails,
        )

    def plan(self, learner_text: str, kc: str) -> dict:
        """只决定「这一回合该怎么教」，不生成长文本；未过先修返回 blocked_by_prereq。"""
        gate = self.gate(kc)
        sig = self.signals(learner_text, kc)
        if not gate["open"]:
            blocked = [m["id"] for m in gate["missing"]]
            return {
                "kc": kc, "action": None, "impasse": None, "band": None,
                "frustration": sig.consecutive_no_progress,
                "reason": "先修未掌握：" + ", ".join(blocked),
                "policy_version": POLICY_VERSION,
                "blocked_by_prereq": blocked, "gate": gate,
            }
        dec = dict(select_action(sig))
        dec.update({"kc": kc, "blocked_by_prereq": [], "gate": gate})
        return dec

    def complete(self, learner_text: str, kc: str, tutor_text: str,
                 decision: dict | None = None, correct: bool | None = None) -> TurnRecord:
        """收下这一回合的导师输出：判披露、落审计、按需落证据。"""
        dec = decision or self.plan(learner_text, kc)
        if dec.get("action") is None:
            raise PrereqBlocked(dec)
        verdict = disclosure_verdict(tutor_text, dec["action"])
        rec = TurnRecord(self.session_id, self.learner_id, learner_text, dec,
                         verdict, tutor_text)
        self.turns.append(rec)
        self.audit.record(self.session_id, dec, verdict)

        if correct is not None:
            self.store.append(self.learner_id, Evidence(
                kind="attempt", kc=kc, correct=correct, at=_now(),
                source=f"{self.session_id}:turn{len(self.turns)}",
            ))
            if correct:
                self._no_progress = 0
                self._fails = 0
            else:
                self._no_progress += 1
                self._fails += 1
        return rec

    def export(self) -> dict:
        from .policy import load_params

        versions = sorted({t.decision.get("policy_version") for t in self.turns
                           if t.decision.get("policy_version")})
        return {
            "session_id": self.session_id,
            "learner_id": self.learner_id,
            "turns": [t.to_dict() for t in self.turns],
            "audit": self.audit.export(),
            "policy_versions": versions,
            # 参数快照：只存版本号不足以重算历史决策（pedagogical-policy「版本随会话落账」）
            "params": {v: load_params(v) for v in versions},
        }


def _now() -> float:
    """证据时间戳用墙钟：衰减（learner-model「随时间衰减」）才有意义；
    重放一致性来自证据里存的时间戳，不依赖写入时刻。"""
    return time.time()