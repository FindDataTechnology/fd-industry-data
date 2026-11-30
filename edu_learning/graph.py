"""知识点图谱（窄主题：微积分·极限）的机读定义与校验。

数据源 = `data/limits_graph.json`（由 limits-graph.md 手工维护后导出）。
约束：无环、每点有定义与示例题、错因标签封闭、每错因至少关联一个知识点。
"""
from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"


class GraphError(ValueError):
    pass


def load_graph(path: Path | None = None) -> dict:
    p = Path(path) if path else DATA / "limits_graph.json"
    if not p.exists():
        raise GraphError(f"graph file missing: {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def kc_index(graph: dict) -> dict[str, dict]:
    return {kc["id"]: kc for kc in graph.get("knowledge_points") or []}


def error_index(graph: dict) -> dict[str, dict]:
    return {e["id"]: e for e in graph.get("errors") or []}


def _has_cycle(edges: list[tuple[str, str]]) -> list[str] | None:
    """返回一条环路径；无环返回 None。"""
    adj: dict[str, list[str]] = {}
    for src, dst in edges:
        adj.setdefault(src, []).append(dst)
    WHITE, GREY, BLACK = 0, 1, 2
    color = {n: WHITE for n in adj}
    stack: list[str] = []

    def visit(n: str) -> list[str] | None:
        color[n] = GREY
        stack.append(n)
        for m in adj.get(n, []):
            if color.get(m, WHITE) == GREY:
                i = stack.index(m)
                return stack[i:] + [m]
            if color.get(m, WHITE) == WHITE:
                got = visit(m)
                if got:
                    return got
        color[n] = BLACK
        stack.pop()
        return None

    for n in list(adj):
        if color[n] == WHITE:
            got = visit(n)
            if got:
                return got
    return None


def validate(graph: dict) -> list[str]:
    """返回问题清单；空 = 通过。"""
    problems: list[str] = []
    kcs = graph.get("knowledge_points") or []
    errs = graph.get("errors") or []
    if not kcs:
        return ["graph has no knowledge_points"]

    ids: set[str] = set()
    for kc in kcs:
        kid = kc.get("id")
        if not kid:
            problems.append("a knowledge point has no id")
            continue
        if kid in ids:
            problems.append(f"duplicate kc id: {kid}")
        ids.add(kid)
        if not kc.get("definition"):
            problems.append(f"{kid}: missing definition")
        if not (kc.get("examples") or []):
            problems.append(f"{kid}: missing at least one example")

    edges: list[tuple[str, str]] = []
    for kc in kcs:
        kid = kc.get("id")
        if not kid:
            continue  # 已在上一轮记为「no id」；此处跳过，避免 KeyError 崩溃
        for pre in kc.get("prereq") or []:
            if pre not in ids:
                problems.append(f"{kid}: prereq not found: {pre}")
                continue
            edges.append((pre, kid))
    cyc = _has_cycle(edges)
    if cyc:
        problems.append("prerequisite cycle: " + " -> ".join(cyc))

    err_ids: set[str] = set()
    for e in errs:
        eid = e.get("id")
        if not eid:
            problems.append("an error label has no id")
            continue
        if eid in err_ids:
            problems.append(f"duplicate error id: {eid}")
        err_ids.add(eid)
        kcs_of = e.get("kcs") or []
        if not kcs_of:
            problems.append(f"{eid}: must link at least one knowledge point")
        for k in kcs_of:
            if k not in ids:
                problems.append(f"{eid}: links unknown kc {k}")
    return problems


def assert_valid(graph: dict) -> None:
    problems = validate(graph)
    if problems:
        raise GraphError("; ".join(problems))


def is_known_error(graph: dict, label: str) -> bool:
    """错因封闭：只有表内的标签才算数。"""
    return label in error_index(graph)