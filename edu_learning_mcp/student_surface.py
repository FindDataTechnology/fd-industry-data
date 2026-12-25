"""学生可见面（P1-3）：/learn 页面 + /learn/api/* 同源 JSON 接口。

身份：匿名 learner_id 走 HttpOnly cookie `edu_learner`（32 位 hex，服务端首次访问生成）。
接口不接受客户端传入 learner_id —— 学习者只能读写自己 cookie 对应的证据，避免越权。
写面只有「收回合（learn_turn，判披露）」与「记作答（learn_attempt）」；不挂目录写工具
（edu_subscribe 等不在本服务），删除/导出仍只在需鉴权的 MCP 面（learn_delete / learn_export）。
"""
from __future__ import annotations

import json
import re
import secrets
from typing import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from edu_learning.graph import error_index, kc_index, load_graph, prereqs_of
from edu_learning.policy import load_gating_params

from .student_page import LEARN_PAGE_HTML

COOKIE_NAME = "edu_learner"
COOKIE_MAX_AGE = 365 * 24 * 3600
_LEARNER_RE = re.compile(r"^[0-9a-f]{32}$")
GATE_EPS = 1e-6
MAX_TEXT = 4000


def new_learner_id() -> str:
    return secrets.token_hex(16)


def learner_from_cookie(request: Request) -> str:
    """cookie 合法则沿用，否则新发一个匿名 learner_id（不信任任何客户端 id 参数）。"""
    raw = request.cookies.get(COOKIE_NAME, "")
    return raw if _LEARNER_RE.match(raw) else new_learner_id()


def _with_cookie(resp: Response, learner_id: str) -> Response:
    resp.set_cookie(COOKIE_NAME, learner_id, max_age=COOKIE_MAX_AGE, path="/learn",
                    httponly=True, samesite="lax")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def _json(payload: dict, learner_id: str, status: int = 200) -> Response:
    return _with_cookie(JSONResponse(payload, status_code=status), learner_id)


def _session_id(learner_id: str) -> str:
    return f"web-{learner_id[:12]}"


async def _body(request: Request) -> tuple[dict | None, Response | None]:
    ctype = request.headers.get("content-type", "")
    if not ctype.startswith("application/json"):
        return None, JSONResponse({"error": "require_application_json"}, status_code=415)
    try:
        data = await request.json()
    except (json.JSONDecodeError, ValueError):
        return None, JSONResponse({"error": "bad_json"}, status_code=400)
    if not isinstance(data, dict):
        return None, JSONResponse({"error": "body_must_be_object"}, status_code=400)
    return data, None


def _unlocked(kc_id: str, graph: dict, state_all: dict, threshold: float) -> bool:
    for pid in [p["id"] for p in prereqs_of(kc_id_index(graph)[kc_id]) if p["kind"] == "hard"]:
        mastery = (state_all.get(pid) or {}).get("mastery", 0.5)
        if mastery < threshold - GATE_EPS:
            return False
    return True


def kc_id_index(graph: dict) -> dict:
    return {k["id"]: k for k in graph["knowledge_points"]}


def _overview(api: dict, learner_id: str, kc: str | None) -> dict:
    graph = api["graph"]()
    g = load_graph()
    by_id = {k["id"]: k for k in g["knowledge_points"]}
    names = {k["id"]: k.get("name", k["id"]) for k in g["knowledge_points"]}
    err_names = {e["id"]: e.get("name", e["id"]) for e in g.get("errors", [])}
    state_all = api["state"](learner_id).get("knowledge", {})
    due = api["due"](learner_id, limit=10)
    threshold = float(load_gating_params()["mastery_threshold"])
    sid = _session_id(learner_id)

    ids = [k["id"] for k in g["knowledge_points"]]
    suggested = None
    for kid in ids:
        if _unlocked(kid, g, state_all, threshold) and \
                (state_all.get(kid) or {}).get("mastery", 0.5) < threshold - GATE_EPS:
            suggested = kid
            break
    if suggested is None:
        suggested = due["due"][0]["kc"] if due["due"] else ids[0]
    if not kc or kc not in by_id:
        kc = suggested

    k = by_id[kc]
    pre = []
    for p in prereqs_of(k):
        pre.append({"id": p["id"], "name": names.get(p["id"], p["id"]), "kind": p["kind"],
                    "mastery": round((state_all.get(p["id"]) or {}).get("mastery", 0.5), 4)})
    misc = k.get("misconception")
    modules: list[str] = []
    for row in g["knowledge_points"]:
        mod = row.get("module") or "未分组"
        if mod not in modules:
            modules.append(mod)
    return {
        "learner_tail": learner_id[-6:],
        "modules": modules,
        "knowledge_points": [
            {"id": row["id"], "name": row.get("name", row["id"]),
             "module": row.get("module") or "未分组"}
            for row in graph["knowledge_points"]
        ],
        "errors": graph.get("errors", []),
        "suggested_kc": suggested,
        "kc": {
            "id": kc, "name": k.get("name", kc), "module": k.get("module") or "未分组",
            "definition": k.get("definition", ""), "examples": k.get("examples", []),
            "prereqs": pre,
            "misconception": {"id": misc, "name": err_names.get(misc, misc)} if misc else None,
        },
        "mastery": api["state"](learner_id, kc),
        "plan": api["plan"](learner_id, sid, kc, ""),
        "due": due,
        "state": state_all,
    }


def register_student_routes(mcp, api: dict) -> None:
    """把学生页与 JSON 接口挂到 FastMCP 的 HTTP 路径上（api 为 learn_* 工具函数表）。"""

    async def page(request: Request) -> Response:
        learner_id = learner_from_cookie(request)
        return _with_cookie(HTMLResponse(LEARN_PAGE_HTML), learner_id)

    async def overview(request: Request) -> Response:
        learner_id = learner_from_cookie(request)
        return _json(_overview(api, learner_id, request.query_params.get("kc")), learner_id)

    async def plan(request: Request) -> Response:
        learner_id = learner_from_cookie(request)
        data, err = await _body(request)
        if err:
            return _with_cookie(err, learner_id)
        kc = data.get("kc")
        if not isinstance(kc, str) or kc not in kc_index(load_graph()):
            return _json({"error": "unknown_kc", "kc": kc}, learner_id, 400)
        text = str(data.get("learner_text") or "")[:MAX_TEXT]
        dec = api["plan"](learner_id, _session_id(learner_id), kc, text)
        return _json({"plan": dec, "state": api["state"](learner_id, kc)}, learner_id)

    async def turn(request: Request) -> Response:
        learner_id = learner_from_cookie(request)
        data, err = await _body(request)
        if err:
            return _with_cookie(err, learner_id)
        kc = data.get("kc")
        if not isinstance(kc, str) or kc not in kc_index(load_graph()):
            return _json({"error": "unknown_kc", "kc": kc}, learner_id, 400)
        tutor_text = data.get("tutor_text")
        if not isinstance(tutor_text, str) or not tutor_text.strip():
            return _json({"error": "tutor_text_required"}, learner_id, 400)
        correct = data.get("correct")
        if correct is not None and not isinstance(correct, bool):
            return _json({"error": "correct_must_be_bool_or_null"}, learner_id, 400)
        learner_text = str(data.get("learner_text") or "")[:MAX_TEXT]
        out = api["turn"](learner_id, _session_id(learner_id), kc, learner_text,
                          tutor_text[:MAX_TEXT], correct=correct)
        return _json({"turn": out, "state": api["state"](learner_id, kc)}, learner_id)

    async def attempt(request: Request) -> Response:
        learner_id = learner_from_cookie(request)
        data, err = await _body(request)
        if err:
            return _with_cookie(err, learner_id)
        kc = data.get("kc")
        if not isinstance(kc, str) or kc not in kc_index(load_graph()):
            return _json({"error": "unknown_kc", "kc": kc}, learner_id, 400)
        correct = data.get("correct")
        if not isinstance(correct, bool):
            return _json({"error": "correct_must_be_bool"}, learner_id, 400)
        elapsed = data.get("elapsed")
        if elapsed is not None and (not isinstance(elapsed, (int, float)) or isinstance(elapsed, bool)
                                    or elapsed < 0):
            return _json({"error": "bad_elapsed"}, learner_id, 400)
        error = data.get("error")
        if error is not None and (not isinstance(error, str) or error not in error_index(load_graph())):
            return _json({"error": "unknown_error_label"}, learner_id, 400)
        out = api["attempt"](learner_id, _session_id(learner_id), kc, correct,
                             source="learn-web", error=error,
                             elapsed=float(elapsed) if elapsed is not None else None)
        if out.get("error"):
            return _json({"error": out["error"], "detail": out}, learner_id, 400)
        return _json({"attempt": out, "state": api["state"](learner_id, kc),
                      "due": api["due"](learner_id, limit=10)}, learner_id)

    mcp.custom_route("/learn", methods=["GET"])(page)
    mcp.custom_route("/learn/", methods=["GET"])(page)
    mcp.custom_route("/learn/api/overview", methods=["GET"])(overview)
    mcp.custom_route("/learn/api/plan", methods=["POST"])(plan)
    mcp.custom_route("/learn/api/turn", methods=["POST"])(turn)
    mcp.custom_route("/learn/api/attempt", methods=["POST"])(attempt)