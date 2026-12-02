"""启材课堂 MCP：把 OpenMAIC 的生成能力包成三个工具，供智能体调用。

环境：
  OPENMAIC_URL           OpenMAIC 基址（同 compose 内 http://openmaic:3000）
  OPENMAIC_ACCESS_CODE   ACCESS_CODE（不落源码）
  EDU_CLASSROOM_PORT     监听端口，默认 8413
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import urllib.request
from pathlib import Path

from fastmcp import FastMCP

from edu_assembly import openmaic

mcp = FastMCP(
    name="edu-classroom",
    instructions=(
        "启材课堂：用课堂素材生成 OpenMAIC 互动课堂。classroom_material 生成素材 Markdown；"
        "classroom_generate 提交生成任务并返回 run_id；classroom_status 查询终态与课堂 URL。"
        "素材必须来自启材目录并带来源与许可；卡层只给外链。"
    ),
)


def _base() -> str:
    return os.environ.get("OPENMAIC_URL", "http://openmaic:3000").rstrip("/")


def _code() -> str:
    return os.environ.get("OPENMAIC_ACCESS_CODE", "")


def _public_url(url: str | None) -> str | None:
    """OpenMAIC 返回的是容器内 URL；换成对外可达基址（若配置）。"""
    pub = os.environ.get("OPENMAIC_PUBLIC_URL", "").rstrip("/")
    if url and pub:
        return url.replace(_base(), pub)
    return url


def _get(path: str) -> dict:
    auth = openmaic._auth_headers(_base(), _code())  # noqa: SLF001 - same package
    req = urllib.request.Request(f"{_base()}{path}", headers=auth)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


@mcp.tool
def classroom_material(course: dict) -> dict:
    """课程产物（course + license_manifest）→ 课堂素材 Markdown 与 requirement。"""
    manifest = course.get("license_manifest") or {}
    course = course.get("course") or course
    material = openmaic.material_markdown(course, manifest)
    return {"material_markdown": material, "requirement": openmaic.requirement(course)}


@mcp.tool
def classroom_generate(requirement: str, material_markdown: str, wait: bool = False) -> dict:
    """提交课堂生成任务；wait=False 立即返回 run_id，wait=True 最多等 30 分钟到终态。"""
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write(material_markdown)
        path = f.name
    try:
        job = openmaic.submit(_base(), Path(path), requirement,
                              access_code=_code(), poll=wait,
                              timeout_s=1800 if wait else 30)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    final = job.get("final") or {}
    return {
        "run_id": job.get("runId") or job.get("jobId"),
        "status": final.get("status") or job.get("status"),
        "classroom": _public_url((final.get("result") or {}).get("url")),
        "raw": job if not wait else {"status": final.get("status")},
    }


@mcp.tool
def classroom_status(run_id: str) -> dict:
    """查询生成任务状态；completed 时返回课堂 URL。"""
    d = _get(f"/api/generate-classroom/{run_id}")
    result = d.get("result") or {}
    return {
        "run_id": run_id,
        "status": d.get("status"),
        "run_state": d.get("runState"),
        "scenes_generated": d.get("scenesGenerated"),
        "classroom": _public_url(result.get("url")),
        "error": d.get("error"),
    }


def main() -> None:
    port = int(os.environ.get("EDU_CLASSROOM_PORT", "8413"))
    mcp.run(transport="http", host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
