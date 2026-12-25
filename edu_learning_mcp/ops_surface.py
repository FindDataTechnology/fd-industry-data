"""教育方案 ops 公开只读面：`GET /learn/api/ops`。

后端由 `edu_learning.ops_report` 生成（评估 + 监控 + 指标），这里只做缓存与
CORS/响应头：pack dashboard 运行在 `sandbox allow-scripts` 的 opaque origin 里，
必须允许任意 origin 读这份**无凭据、无个人明细**的聚合 JSON。
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from edu_learning.graph import DATA
from edu_learning.ops_report import OPS_SCHEMA, build_ops_report

OPS_CACHE_TTL_SECONDS = 300
_CACHE: dict[str, object] = {"key": None, "at": 0.0, "payload": None}


def _root() -> Path:
    return Path(os.environ.get("EDU_LEARNING_DATA", "/data/edu_learning"))


def _cache_key(root: Path) -> tuple:
    files = (
        DATA / "calculus_graph.json",
        DATA / "policy_params.json",
        DATA / "anchors.jsonl",
        DATA / "anchors_candidates.jsonl",
    )
    stamps = []
    for path in files:
        try:
            stamps.append((str(path), path.stat().st_mtime_ns))
        except OSError:
            stamps.append((str(path), None))
    return (str(root), *stamps)


def ops_payload(*, now: float | None = None, force: bool = False) -> dict:
    """返回缓存后的方案读数（默认 5 分钟；评估约 2s，不能在每次请求里重跑）。"""
    root = _root()
    key = _cache_key(root)
    now = time.time() if now is None else float(now)
    if not force and _CACHE.get("key") == key and _CACHE.get("payload") is not None:
        if now - float(_CACHE.get("at") or 0.0) < OPS_CACHE_TTL_SECONDS:
            return _CACHE["payload"]  # type: ignore[return-value]
    payload = build_ops_report(root, now=now)
    _CACHE.update({"key": key, "at": now, "payload": payload})
    return payload


def _headers() -> dict[str, str]:
    return {
        "Access-Control-Allow-Origin": "*",
        "Cache-Control": "public, max-age=60",
        "X-Content-Type-Options": "nosniff",
    }


def register_ops_route(mcp) -> None:
    async def ops(_request: Request) -> Response:
        try:
            payload = ops_payload()
        except Exception as exc:  # noqa: BLE001 - 公开读面必须返回可诊断的失败 JSON
            return JSONResponse(
                {
                    "schema": OPS_SCHEMA,
                    "domain": "education",
                    "available": False,
                    "error": f"{type(exc).__name__}: {str(exc)[:160]}",
                },
                status_code=503,
                headers=_headers(),
            )
        return JSONResponse(payload, headers=_headers())

    mcp.custom_route("/learn/api/ops", methods=["GET"])(ops)
    mcp.custom_route("/learn/api/ops/", methods=["GET"])(ops)