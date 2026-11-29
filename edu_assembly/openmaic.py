"""课程产物 → OpenMAIC 课堂生成请求（素材 + requirement）。

只做「许可证可交付的素材包」与标准生成请求；渲染/多智能体由 OpenMAIC 自己跑。
请求契约（OpenMAIC Generate Flow）：POST /api/generate-classroom 只接受
`requirement` 与 `materialIds`；素材先 POST /api/materials（raw body）。
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path

MATERIAL_NAME = "course-material.md"


def requirement(course: dict, material_id: str | None = None) -> str:
    sections = "、".join(s["title"] for s in course.get("outline") or [])
    licenses = course.get("license_manifest") or {}
    return (
        f"根据上传的课程素材，为「{course['title']}」生成一节互动课堂。"
        f"章节：{sections}。"
        "要求：每个知识点标注素材来源与许可；只使用素材中列出的链接与元数据，不得扩写未提供的正文；"
        "涉及禁商用（NC）素材时，在课堂中明确标注不可用于付费内容。"
        + (f" 课程素材 id: {material_id}。" if material_id else "")
    )


def material_markdown(course: dict, manifest: dict | None = None) -> str:
    lines = [f"# {course['title']}", "", f"课程 id：`{course['course_id']}`", ""]
    for section in course.get("outline") or []:
        lines.append(f"## {section['title']}")
        for item in section.get("items") or []:
            c = item["citation"]
            tag = "仅外链" if item["delivery"] == "link_only" else "正文"
            lines.append(
                f"- [{c['attribution']}]({c['source_url']}) — 许可 `{c['license_layer']}`，"
                f"commercial_ok={str(c['commercial_ok']).lower()}，{tag}，"
                f"item_id=`{item['item_id']}`，as_of={c['as_of']}"
            )
        lines.append("")
    if manifest:
        agg = manifest.get("aggregate") or {}
        lines += [
            "## 许可聚合",
            f"- 课程可商用：{str(agg.get('commercial_ok')).lower()}",
            "- 必需署名：",
            *[f"  - {a}" for a in agg.get("required_attributions") or []],
            "- 仅外链条目：" + (", ".join(agg.get("link_only") or []) or "无"),
            "",
        ]
    for gap in course.get("gaps") or []:
        lines.append(f"> 缺口：{gap['concept']}（{gap['reason']}）")
    return "\n".join(lines).rstrip() + "\n"


def export_bundle(result: dict, outdir: str | Path) -> dict:
    """写出 material + requirement + 预填请求；不触网。"""
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    course = result["course"]
    material = material_markdown(course, result.get("license_manifest"))
    (out / MATERIAL_NAME).write_text(material, encoding="utf-8")
    req = requirement(course)
    (out / "requirement.txt").write_text(req, encoding="utf-8")
    request = {"requirement": req}
    (out / "openmaic_request.json").write_text(
        json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"material": str(out / MATERIAL_NAME), "requirement": req, "request": request}


def _post(url: str, body: bytes, headers: dict) -> dict:
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def _auth_headers(base: str, access_code: str) -> dict:
    """自托管 ACCESS_CODE 用 cookie，Live Demo 用 Bearer；先试 cookie。"""
    if not access_code:
        return {}
    try:
        req = urllib.request.Request(
            f"{base}/api/access-code/verify",
            data=json.dumps({"code": access_code}).encode(),
            method="POST", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            cookies = r.headers.get_all("Set-Cookie") or []
        pairs = [c.split(";", 1)[0] for c in cookies if "=" in c]
        if pairs:
            return {"Cookie": "; ".join(pairs)}
    except Exception:  # noqa: BLE001 - 自托管无 access-code 或 Live Demo：回落 Bearer
        pass
    return {"Authorization": f"Bearer {access_code}"}


def submit(url: str, material_path: Path, req_text: str,
           access_code: str = "", poll: bool = True, timeout_s: int = 1800) -> dict:
    """上传素材并提交生成任务；返回提交响应（poll=True 时含最终状态）。"""
    base = url.rstrip("/")
    auth = _auth_headers(base, access_code)
    raw = Path(material_path).read_bytes()
    up_headers = {"Content-Type": "text/markdown",
                  "X-Material-Filename": MATERIAL_NAME, **auth}
    up = _post(f"{base}/api/materials", raw, up_headers)
    material_id = (up.get("material") or {}).get("id") or up.get("id") or up.get("materialId")
    if not material_id:
        raise RuntimeError(f"material upload returned no id: {json.dumps(up)[:300]}")
    payload = {"requirement": req_text, "materialIds": [material_id]}
    job = _post(f"{base}/api/generate-classroom",
                json.dumps(payload).encode("utf-8"),
                {"Content-Type": "application/json", **auth})
    if not poll:
        return job
    poll_url = job.get("pollUrl") or f"{base}/api/generate-classroom/{job.get('jobId')}"
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        with urllib.request.urlopen(
                urllib.request.Request(poll_url, headers=auth), timeout=60) as r:
            status = json.loads(r.read().decode("utf-8"))
        state = status.get("status") or status.get("state")
        if state in ("succeeded", "failed", "cancelled"):
            return {**job, "final": status}
        time.sleep(5)
    return {**job, "final": {"status": "timeout"}}


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog="edu-openmaic")
    ap.add_argument("--dir", required=True, help="课程产物目录（含 course.json / license_manifest.json）")
    ap.add_argument("--out", help="bundle 输出目录（默认 <dir>/openmaic）")
    ap.add_argument("--url", default=os.environ.get("OPENMAIC_URL", ""))
    ap.add_argument("--access-code", default=os.environ.get("OPENMAIC_ACCESS_CODE", ""))
    ap.add_argument("--submit", action="store_true", help="上传并提交生成任务")
    args = ap.parse_args(argv)

    root = Path(args.dir)
    result = {
        "course": json.loads((root / "course.json").read_text(encoding="utf-8")),
        "license_manifest": json.loads((root / "license_manifest.json").read_text(encoding="utf-8")),
    }
    bundle = export_bundle(result, args.out or root / "openmaic")
    print(json.dumps({"bundle": bundle["material"], "requirement": bundle["requirement"]},
                     ensure_ascii=False, indent=2))
    if args.submit:
        if not args.url:
            print("OPENMAIC_URL 未设置，未提交", file=sys.stderr)
            return 2
        out = submit(args.url, Path(bundle["material"]), bundle["requirement"],
                     access_code=args.access_code)
        print(json.dumps(out, ensure_ascii=False)[:2000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
