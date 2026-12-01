"""三方对账：课程产物 == 许可清单 == 导出包，逐 item_id。

用法：python -m edu_assembly.check_consistency --dir <CLI 输出目录>
退出码：0 一致；1 有差异；2 判不出（文件缺失/解析失败）。
"""
from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path


def check(course: dict, manifest: dict, imscc: Path) -> list[str]:
    problems: list[str] = []
    course_ids = sorted({it["item_id"] for s in course.get("outline") or [] for it in s.get("items") or []})
    manifest_ids = sorted({it["item_id"] for it in manifest.get("items") or []})
    if course_ids != manifest_ids:
        problems.append(f"课程引用与许可清单不一致：{sorted(set(course_ids) ^ set(manifest_ids))}")

    with zipfile.ZipFile(imscc) as zf:
        # 不能用 Path(n).stem 还原 id：含 "/" 的 item_id（DOAB handle 如 20.500.12854/1）
        # 在包内是嵌套路径 links/<id>.xml，stem 只剩最后一段，会误判不一致。
        packed = sorted(
            n[len("links/"):-len(".xml")] for n in zf.namelist()
            if n.startswith("links/") and n.endswith(".xml"))
    if packed != course_ids:
        problems.append(f"包内链接与课程引用不一致：{sorted(set(packed) ^ set(course_ids))}")

    agg = manifest.get("aggregate") or {}
    items = manifest.get("items") or []
    # 空课程时 aggregate.commercial_ok 有意为 False（见 license.build_manifest），
    # all([])==True 会误报「宽于」——只有非空才比较，避免对合法空课程判不一致。
    if items and bool(agg.get("commercial_ok")) != all(it.get("commercial_ok") for it in items):
        problems.append("聚合 commercial_ok 宽于逐条许可")
    link_only = sorted({it["item_id"] for s in course.get("outline") or []
                        for it in s.get("items") or [] if it.get("delivery") == "link_only"})
    if sorted(agg.get("link_only") or []) != link_only:
        problems.append("aggregate.link_only 与课程 delivery 不一致")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="CLI 输出目录（含 course.json / license_manifest.json / course.imscc）")
    args = ap.parse_args(argv)
    root = Path(args.dir)
    try:
        course = json.loads((root / "course.json").read_text(encoding="utf-8"))
        manifest = json.loads((root / "license_manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"判不出：{e}", file=sys.stderr)
        return 2
    try:
        problems = check(course, manifest, root / "course.imscc")
    except (OSError, zipfile.BadZipFile) as e:
        # 包缺失/损坏 = 判不出（docstring 退出码 2），不是「有差异」。
        print(f"判不出：{e}", file=sys.stderr)
        return 2
    if problems:
        for p in problems:
            print(f"✗ {p}")
        return 1
    print("✓ 三方一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
