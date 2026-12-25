"""启材学习 MCP：把学习者模型、先修门控、FSRS 复习与教学策略包成工具面。

工具面刻意很小（8 个），每个都对应 spec 里的一条硬约束：
- 没有「直接写掌握度」的工具（learner-model R1）；
- 错因只能从闭表取（R2）；
- 每个回合都返回披露判定（pedagogical-policy R2）；
- 导出/删除必须可用（R4）；
- learn_plan 只能出「先修 hard 边都掌握」的知识点，未过返回 blocked_by_prereq（P1-2）；
- learn_due 给 FSRS-6 到期复习队列（P1-2）。

环境：
  EDU_LEARNING_DATA  证据库与导出目录，默认 /data/edu_learning
  EDU_LEARNING_PORT  监听端口，默认 8414
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from fastmcp import FastMCP

from edu_learning.graph import error_index, kc_index, load_graph, prereq_ids, prereqs_of
from edu_learning.model import Evidence
from edu_learning.policy import load_speed_params
from edu_learning.review import due_queue
from edu_learning.session import PrereqBlocked, Session
from edu_learning.store import EvidenceStore

from .ops_surface import register_ops_route
from .student_surface import register_student_routes

mcp = FastMCP(
    name="edu-learning",
    instructions=(
        "启材学习：维护学习者状态与教学策略。learn_plan 决定这一回合该怎么教"
        "（先修 hard 边未掌握时返回 blocked_by_prereq）；learn_turn 收下导师输出并判披露；"
        "learn_state 看掌握度与推导来源；learn_attempt 记作答（带 elapsed 时，答对但慢算弱掌握）；"
        "learn_due 取 FSRS-6 到期复习队列；learn_export / learn_delete 管学习者数据。"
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
    """返回知识点（含 hard/soft 先修边与错因）与封闭错因表（教学决策的唯一合法标签来源）。"""
    g = load_graph()
    return {
        "schema": g.get("schema"),
        "knowledge_points": [
            {
                "id": k["id"],
                "name": k["name"],
                "module": k.get("module"),
                "prereq": prereq_ids(k),   # 兼容旧字段：全部先修 id（hard+soft）
                "prereqs": prereqs_of(k),  # 新字段：[{id, kind: hard|soft}]
                "misconception": k.get("misconception"),
            }
            for k in g["knowledge_points"]
        ],
        "errors": [{"id": e["id"], "name": e["name"]} for e in g["errors"]],
    }


@mcp.tool
def learn_plan(learner_id: str, session_id: str, kc: str, learner_text: str = "") -> dict:
    """决定这一回合该怎么教（不生成文本）：先修门控 → 僵局类型、动作、理由、策略版本。

    先修 hard 边未掌握时返回 blocked_by_prereq 列表且 action=null（该知识点尚未解锁）。
    """
    if kc not in kc_index(load_graph()):
        return {"error": "unknown_kc", "kc": kc}
    return _session(session_id, learner_id).plan(learner_text, kc)


@mcp.tool
def learn_turn(learner_id: str, session_id: str, kc: str, learner_text: str,
               tutor_text: str, correct: bool | None = None) -> dict:
    """收下一回合：判披露越界、落审计、按需落证据。返回判定与是否越界；未解锁返回 blocked_by_prereq。"""
    if kc not in kc_index(load_graph()):
        return {"error": "unknown_kc", "kc": kc}
    s = _session(session_id, learner_id)
    try:
        rec = s.complete(learner_text, kc, tutor_text, correct=correct)
    except PrereqBlocked as exc:
        return {"error": "blocked_by_prereq",
                "blocked_by_prereq": exc.decision.get("blocked_by_prereq") or [],
                "gate": exc.decision.get("gate"),
                "reason": exc.decision.get("reason")}
    return {
        "decision": rec.decision,
        "disclosure": rec.verdict,
        "breached": (rec.verdict or {}).get("breached", False),
    }


@mcp.tool
def learn_state(learner_id: str, kc: str | None = None) -> dict:
    """查掌握度；给 kc 时返回推导来源（证据计数、正确数、慢答数、衰减规则、规则版本）。"""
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
                  source: str = "", error: str | None = None,
                  elapsed: float | None = None) -> dict:
    """记一次作答（唯一写证据的入口）。error 必须是闭表标签，否则拒绝。

    elapsed（秒）可选：答对但超过 policy_params.speed.slow_seconds = 弱掌握（alpha 只加 0.4 权重）。
    """
    g = load_graph()
    if kc not in kc_index(g):
        return {"error": "unknown_kc", "kc": kc}
    if error is not None and error not in error_index(g):
        return {"error": "unknown_error_label", "label": error,
                "allowed": sorted(error_index(g))}
    if elapsed is not None and elapsed < 0:
        return {"error": "bad_elapsed", "elapsed": elapsed}
    slow_threshold = float(load_speed_params()["slow_seconds"])
    slow = bool(elapsed is not None and elapsed > slow_threshold)
    meta: dict = {}
    if error:
        meta["error"] = error
    if elapsed is not None:
        meta["elapsed"] = float(elapsed)
        meta["slow"] = slow
        meta["slow_threshold"] = slow_threshold
    s = _session(session_id, learner_id)
    s.store.append(learner_id, Evidence(
        kind="attempt", kc=kc, correct=bool(correct),
        at=time.time(), source=source or f"{session_id}:manual",
        meta=meta,
    ))
    out = {"ok": True, "kc": kc, "mastery": round(s.store.state(learner_id)[kc].mastery, 4)}
    if elapsed is not None:
        out.update({"slow": slow, "elapsed": float(elapsed), "slow_threshold": slow_threshold})
    return out


@mcp.tool
def learn_due(learner_id: str, limit: int = 20, at: float | None = None) -> dict:
    """FSRS-6 到期复习队列：按证据重放出的记忆卡，返回 due_at <= now 的知识点（最久到期在前）。"""
    when = time.time() if at is None else float(at)
    return due_queue(_store().events(learner_id), at=when, limit=limit)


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


# 学生可见面（P1-3）：/learn 页面 + /learn/api/* 同源接口（匿名 learner cookie 身份）。
# 复用同一组 learn_* 函数，不新增第二条业务逻辑；不暴露 learn_delete / 目录写工具。
register_student_routes(mcp, {
    "graph": learn_graph, "plan": learn_plan, "turn": learn_turn,
    "state": learn_state, "attempt": learn_attempt, "due": learn_due,
})
# 方案运营读数（评估 + 监控指标）：公开只读、聚合、无个人明细，供 FACET ops 读面与 pack dashboard 拉取。
register_ops_route(mcp)


def main() -> None:
    port = int(os.environ.get("EDU_LEARNING_PORT", "8414"))
    mcp.run(transport="http", host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()