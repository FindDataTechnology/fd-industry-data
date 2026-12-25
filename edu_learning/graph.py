"""知识点图谱（微积分 · 极限→导数→积分）的机读定义与校验。

数据源 = `data/calculus_graph.json`（由 `scripts/build_calculus_graph.py` 生成；人读版
`data/calculus-graph.md`）。旧窄主题 `data/limits_graph.json`（微积分·极限，38 点）保留为
子图 + 合成学习者回归基线。

约束：无环、每点有定义与示例题、错因标签封闭（含每点 misconception）、每错因至少关联
一个知识点；先修边带 `kind`（hard = 必须掌握才解锁；soft = 建议先修，不阻断）。
"""
from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
DEFAULT_GRAPH = DATA / "calculus_graph.json"
LEGACY_GRAPH = DATA / "limits_graph.json"
PREREQ_KINDS = ("hard", "soft")


class GraphError(ValueError):
    pass


def load_graph(path: Path | None = None) -> dict:
    p = Path(path) if path else DEFAULT_GRAPH
    if not p.exists():
        raise GraphError(f"graph file missing: {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def kc_index(graph: dict) -> dict[str, dict]:
    return {kc["id"]: kc for kc in graph.get("knowledge_points") or []}


def error_index(graph: dict) -> dict[str, dict]:
    return {e["id"]: e for e in graph.get("errors") or []}


def prereqs_of(kc: dict) -> list[dict]:
    """返回 [{id, kind}]；兼容旧格式 `prereq: [id, ...]`（视为 hard）。"""
    raw = kc.get("prereqs")
    if raw is None:
        return [{"id": p, "kind": "hard"} for p in (kc.get("prereq") or [])]
    return list(raw)


def prereq_ids(kc: dict, kind: str | None = None) -> list[str]:
    return [p["id"] for p in prereqs_of(kc) if kind is None or p.get("kind") == kind]


def hard_prereqs(graph: dict, kc_id: str) -> list[str]:
    kc = kc_index(graph).get(kc_id)
    return prereq_ids(kc, "hard") if kc else []


def soft_prereqs(graph: dict, kc_id: str) -> list[str]:
    kc = kc_index(graph).get(kc_id)
    return prereq_ids(kc, "soft") if kc else []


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

    # 1) 错因表先建出来（知识点 misconception 要对照它做封闭校验）
    err_ids: set[str] = set()
    for e in errs:
        eid = e.get("id")
        if not eid:
            problems.append("an error label has no id")
            continue
        if eid in err_ids:
            problems.append(f"duplicate error id: {eid}")
        err_ids.add(eid)

    # 2) 知识点：id / 定义 / 示例 / misconception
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
        misc = kc.get("misconception")
        if not misc:
            problems.append(f"{kid}: missing misconception")
        elif misc not in err_ids:
            problems.append(f"{kid}: unknown misconception {misc}")

    # 3) 先修边：格式 {id, kind: hard|soft}，目标存在，无环
    edges: list[tuple[str, str]] = []
    for kc in kcs:
        kid = kc.get("id")
        if not kid:
            continue  # 已在上一轮记为「no id」；此处跳过，避免 KeyError 崩溃
        raw = kc.get("prereqs")
        if raw is None:  # 旧格式 prereq: [id...] 视为 hard
            raw = [{"id": p, "kind": "hard"} for p in (kc.get("prereq") or [])]
        for item in raw:
            if not isinstance(item, dict) or not item.get("id"):
                problems.append(f"{kid}: prereq entry must be {{id, kind}}")
                continue
            pid, kind = item["id"], item.get("kind")
            if kind not in PREREQ_KINDS:
                problems.append(f"{kid}: prereq {pid} kind must be hard|soft")
                continue
            if pid not in ids:
                problems.append(f"{kid}: prereq not found: {pid}")
                continue
            edges.append((pid, kid))
    cyc = _has_cycle(edges)
    if cyc:
        problems.append("prerequisite cycle: " + " -> ".join(cyc))

    # 4) 错因：每错因至少关联一个存在的知识点
    for e in errs:
        eid = e.get("id")
        if not eid:
            continue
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