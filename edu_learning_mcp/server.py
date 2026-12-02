"""启材学习 MCP：把学习者模型与教学策略包成工具面。

工具面刻意很小（7 个），每个都对应 spec 里的一条硬约束：
- 没有「直接写掌握度」的工具（learner-model R1）；
- 错因只能从闭表取（R2）；
- 每个回合都返回披露判定（pedagogical-policy R2）；
- 导出/删除必须可用（R4）。

环境：
  EDU_LEARNING_DATA  证据库与导出目录，默认 /data/edu_learning
  EDU_LEARNING_PORT  监听端口，默认 8414
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from fastmcp import FastMCP

from edu_learning.graph import error_index, kc_index, load_graph
from edu_learning.model import Evidence
from edu_learning.policy import TurnSignals, disclosure_verdict, select_action
from edu_learning.session import Session
from edu_learning.store import EvidenceStore

mcp = FastMCP(
    name="edu-learning",
    instructions=(
        "启材学习：维护学习者状态与教学策略。learn_plan 决定这一回合该怎么教；"
        "learn_turn 收下导师输出并判披露；learn_state 看掌握度与推导来源；"
        "learn_export / learn_delete 管学习者数据。"
        "掌握度只能由证据推导，错因只能取闭表标签，给答案前必须先判披露。"
    ),
)


def _root() -> Path:
    return Path(os.environ.get("EDU_LEARNING_DATA", "/data/edu_learning"))


def _store() -> EvidenceStore:
    return EvidenceStore(_root() / "evidence.jsonl")


_SESSIONS: dict[tuple[str, str], Session] = {}


def _session(session_id: str, learner_id: str) -> Session:
    # 用元组做键：字符串拼 "learner:session" 会被含冒号的 id 撞车（"a"+"b:c" == "a:b"+"c"），
    # 导致跨学习者共用同一 Session、证据记到别人的 learner 上。元组不歧义。
    key = (learner_id, session_id)
    if key not in _SESSIONS:
        _SESSIONS[key] = Session(session_id=session_id, learner_id=learner_id, store=_store())
    return _SESSIONS[key]


@mcp.tool
def learn_graph() -> dict:
    """返回知识点与封闭错因表（教学决策的唯一合法标签来源）。"""
    g = load_graph()
    return {
        "knowledge_points": [
            {"id": k["id"], "name": k["name"], "prereq": k.get("prereq") or []}
            for k in g["knowledge_points"]
        ],
        "errors": [{"id": e["id"], "name": e["name"]} for e in g["errors"]],
    }


@mcp.tool
def learn_plan(learner_id: str, session_id: str, kc: str, learner_text: str = "") -> dict:
    """决定这一回合该怎么教（不生成文本）：僵局类型、动作、理由、策略版本。"""
    if kc not in kc_index(load_graph()):
        return {"error": "unknown_kc", "kc": kc}
    return _session(session_id, learner_id).plan(learner_text, kc)


@mcp.tool
def learn_turn(learner_id: str, session_id: str, kc: str, learner_text: str,
               tutor_text: str, correct: bool | None = None) -> dict:
    """收下一回合：判披露越界、落审计、按需落证据。返回判定与是否越界。"""
    if kc not in kc_index(load_graph()):
        return {"error": "unknown_kc", "kc": kc}
    s = _session(session_id, learner_id)
    rec = s.complete(learner_text, kc, tutor_text, correct=correct)
    return {
        "decision": rec.decision,
        "disclosure": rec.verdict,
        "breached": (rec.verdict or {}).get("breached", False),
    }


@mcp.tool
def learn_state(learner_id: str, kc: str | None = None) -> dict:
    """查掌握度；给 kc 时返回推导来源（证据计数、正确数、衰减规则、规则版本）。"""
    store = _store()
    now = time.time()  # 查询时按当前时间衰减（learner-model「衰减可见」）
    if kc:
        return store.explain_kc(learner_id, kc, at=now)
    st = store.state(learner_id, at=now)
    return {
        "learner": learner_id,
        "knowledge": {
            k: {"mastery": round(v.mastery, 4), "evidence_count": v.evidence_count}
            for k, v in sorted(st.items())
        },
    }


@mcp.tool
def learn_attempt(learner_id: str, session_id: str, kc: str, correct: bool,
                  source: str = "", error: str | None = None) -> dict:
    """记一次作答（唯一写证据的入口）。error 必须是闭表标签，否则拒绝。"""
    g = load_graph()
    if kc not in kc_index(g):
        return {"error": "unknown_kc", "kc": kc}
    if error is not None and error not in error_index(g):
        return {"error": "unknown_error_label", "label": error,
                "allowed": sorted(error_index(g))}
    s = _session(session_id, learner_id)
    s.store.append(learner_id, Evidence(
        kind="attempt", kc=kc, correct=bool(correct),
        at=time.time(), source=source or f"{session_id}:manual",
        meta={"error": error} if error else {},
    ))
    return {"ok": True, "kc": kc, "mastery": round(s.store.state(learner_id)[kc].mastery, 4)}


@mcp.tool
def learn_export(learner_id: str) -> dict:
    """导出学习者全部状态与证据（可独立复现）。"""
    return _store().export(learner_id)


@mcp.tool
def learn_delete(learner_id: str) -> dict:
    """删除学习者全部证据（不可恢复）。"""
    removed = _store().delete(learner_id)
    for k in [k for k in _SESSIONS if k[0] == learner_id]:
        _SESSIONS.pop(k, None)
    return {"deleted_rows": removed, "learner": learner_id}


def main() -> None:
    port = int(os.environ.get("EDU_LEARNING_PORT", "8414"))
    mcp.run(transport="http", host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()