"""CLI：目录 JSONL → 课程产物 + 许可清单 + .imscc。

用法：
    python -m edu_assembly.cli --store /path/catalog.jsonl --topic calculus \
        --target-use noncommercial --out /tmp/course
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from edu_catalog.store import CatalogStore

from .assemble import assemble
from .package import export
from .retrieve import CatalogView


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="edu-assemble")
    ap.add_argument("--store", required=True, help="目录 JSONL（CatalogStore 路径）")
    ap.add_argument("--topic", required=True)
    ap.add_argument("--target-use", choices=("commercial", "noncommercial"), default="noncommercial")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--per-section", type=int, default=3)
    args = ap.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    result = assemble(
        args.topic, CatalogView(CatalogStore(Path(args.store))),
        target_use=args.target_use, per_section=args.per_section,
    )
    (out / "course.json").write_text(
        json.dumps(result["course"], ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "license_manifest.json").write_text(
        json.dumps(result["license_manifest"], ensure_ascii=False, indent=2), encoding="utf-8")
    report = export(result, out / "course.imscc")
    report["gaps"] = result["course"]["gaps"]
    report["excluded"] = result["report"]["excluded"]
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
