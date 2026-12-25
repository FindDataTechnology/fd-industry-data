#!/usr/bin/env python3
"""把 spiders/<src>/manifest.yaml 里的 L2 字段拆到 dataset.yaml / bindings.yaml。

数据分层契约 v0 §4（fd-open-data-mcp/docs/data-layers-contract.md）：L1 manifest
只留采集字段，属于 L2 数据面的四段内容搬去同目录两个文件——

  - functions[].columns  → dataset.yaml  datasets[].columns
  - data_period_field    → dataset.yaml  datasets[0].period_field
  - concepts             → bindings.yaml bindings[]
  - entities             → bindings.yaml entities[]

L1 manifest 的文本**原样保留**（注释不丢）：按行删掉上述块，再用 yaml.safe_load
回读断言「删后 == 原文档减去 L2 字段」；断言不过整份跳过并报错，不写半成品。
dataset.yaml / bindings.yaml 由 yaml.safe_dump 生成（确定性输出，幂等）。

用法：
  python3 scripts/split_manifest_layers.py                  # 全部（已拆的跳过）
  python3 scripts/split_manifest_layers.py --check          # 只报告，不写
  python3 scripts/split_manifest_layers.py spiders/<src>    # 只处理某个源目录

退出码：0 全部完成（或 --check 无待拆）；1 有源拆分失败。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from fd_industry_data import manifest_layers as ml  # noqa: E402


class SplitError(RuntimeError):
    """某份 manifest 无法无损拆分（文本手术结果与 YAML 语义不一致）。"""


def _strip_top_level_block(text: str, key: str) -> str:
    """删掉一个顶层 YAML 键（及其缩进块体 / 列表项）；其余行原样保留。"""
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    pat = re.compile(rf"^{re.escape(key)}\s*:")
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        if pat.match(line):
            i += 1
            while i < n:
                s = lines[i]
                if s.strip() == "":
                    i += 1
                    continue
                if s[0] in (" ", "\t", "-"):
                    i += 1
                    continue
                break
            continue
        out.append(line)
        i += 1
    return "".join(out)


def _strip_columns_blocks(text: str) -> str:
    """删掉 functions[] 条目里的 ``columns:`` 块（任意更深缩进的行）。"""
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        m = re.match(r"^(\s+)columns\s*:\s*(#.*)?$", line)
        if m:
            indent = len(m.group(1))
            i += 1
            while i < n:
                s = lines[i]
                if s.strip() == "":
                    i += 1
                    continue
                ind = len(s) - len(s.lstrip(" "))
                # 块体：更深缩进的行，或与键同缩进的块序列项（合法 YAML：`columns:` 下
                # `  - name: ...` 与键同缩进）
                if ind > indent or (ind == indent and s.lstrip(" ").startswith("-")):
                    i += 1
                    continue
                break
            continue
        out.append(line)
        i += 1
    return "".join(out)


def _tidy(text: str) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.rstrip("\n") + "\n"


def strip_l2_text(text: str, manifest_doc: dict) -> str:
    """Text-level strip of L2 fields; asserts the result parses to the expected doc."""
    stripped = text
    for key in ml.L2_TOP_KEYS:
        if key in manifest_doc:
            stripped = _strip_top_level_block(stripped, key)
    if any("columns" in fn for fn in (manifest_doc.get("functions") or [])
           if isinstance(fn, dict)):
        stripped = _strip_columns_blocks(stripped)
    stripped = _tidy(stripped)
    expected, _, _ = ml.split_document(manifest_doc, "x")
    try:
        parsed = yaml.safe_load(stripped)
    except yaml.YAMLError as e:  # pragma: no cover - defensive
        raise SplitError(f"stripped manifest is not valid YAML: {e}") from e
    if parsed != expected:
        raise SplitError(
            "stripped manifest disagrees with expected L1 document "
            f"(keys parsed={sorted(parsed) if isinstance(parsed, dict) else type(parsed).__name__}, "
            f"expected={sorted(expected)})")
    return stripped


def _dump(doc: dict) -> str:
    return yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, default_flow_style=False)


def split_source(spider_dir: Path, *, write: bool = True) -> dict:
    """拆一个源目录；返回 {source, action, ...}。已拆过（无 L2 泄漏）直接跳过。"""
    src = spider_dir.name
    manifest_file = ml.manifest_path(spider_dir)
    text = manifest_file.read_text(encoding="utf-8")
    doc = yaml.safe_load(text)
    if not isinstance(doc, dict):
        raise SplitError("manifest is not a mapping")
    leaks = ml.l2_leaks(doc)
    if not leaks:
        return {"source": src, "action": "skip", "leaks": []}

    new_manifest, dataset_doc, bindings_doc = ml.split_document(doc, src)
    new_text = strip_l2_text(text, doc)
    if yaml.safe_load(new_text) != new_manifest:  # pragma: no cover - belt & braces
        raise SplitError("post-check failed: stripped manifest != split_document result")

    wrote: list[str] = []
    if write:
        manifest_file.write_text(new_text, encoding="utf-8")
        wrote.append(ml.MANIFEST_FILE)
        if dataset_doc is not None:
            ml.dataset_path(spider_dir).write_text(_dump(dataset_doc), encoding="utf-8")
            wrote.append(ml.DATASET_FILE)
        if bindings_doc is not None:
            ml.bindings_path(spider_dir).write_text(_dump(bindings_doc), encoding="utf-8")
            wrote.append(ml.BINDINGS_FILE)
    return {
        "source": src,
        "action": "split",
        "leaks": leaks,
        "dataset": bool(dataset_doc),
        "bindings": bool(bindings_doc),
        "wrote": wrote,
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="*", help="源目录（缺省 = spiders/*）")
    ap.add_argument("--check", action="store_true", help="只报告，不写文件")
    args = ap.parse_args(argv[1:])

    if args.targets:
        dirs = [Path(t) if Path(t).is_absolute() else REPO / t for t in args.targets]
    else:
        dirs = sorted(p.parent for p in (REPO / "spiders").glob("*/manifest.yaml"))

    results, failed = [], []
    for d in dirs:
        if not (d / ml.MANIFEST_FILE).is_file():
            failed.append((str(d), "no manifest.yaml"))
            continue
        try:
            results.append(split_source(d, write=not args.check))
        except SplitError as e:
            failed.append((d.name, str(e)))

    split = [r for r in results if r["action"] == "split"]
    skipped = [r for r in results if r["action"] == "skip"]
    verb = "would split" if args.check else "split"
    for r in split:
        print(f"  {verb} {r['source']:<32} leaks={len(r['leaks'])} "
              f"dataset={'y' if r['dataset'] else 'n'} bindings={'y' if r['bindings'] else 'n'}")
    for name, err in failed:
        print(f"  FAILED {name}: {err}", file=sys.stderr)
    print(f"split_manifest_layers: {verb} {len(split)}, skipped {len(skipped)} (already L1-only), "
          f"failed {len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))