"""知识点图谱、先修边、错因封闭性与锚集的契约测试（tasks 2.x + P1-1）。"""
from __future__ import annotations

import json

import pytest

from edu_learning.graph import (
    DATA, GraphError, assert_valid, error_index, is_known_error, kc_index,
    load_graph, prereqs_of, validate,
)

ANCHORS = DATA / "anchors.jsonl"
CANDIDATES = DATA / "anchors_candidates.jsonl"


@pytest.fixture(scope="module")
def graph():
    return load_graph()


# ── 2.1 图谱（P1-1：150–300 知识点，hard/soft 边，每条带 misconception）──────
def test_graph_has_enough_kcs(graph):
    kcs = graph["knowledge_points"]
    assert 150 <= len(kcs) <= 300, f"expected 150–300 knowledge points, got {len(kcs)}"


def test_every_kc_has_definition_and_example(graph):
    for kc in graph["knowledge_points"]:
        assert kc.get("definition"), f"{kc['id']} missing definition"
        assert kc.get("examples"), f"{kc['id']} missing example"


def test_every_kc_has_structured_prereqs_and_misconception(graph):
    errs = error_index(graph)
    ids = set(kc_index(graph))
    for kc in graph["knowledge_points"]:
        pre = kc.get("prereqs")
        assert isinstance(pre, list), f"{kc['id']} missing prereqs list"
        for p in pre:
            assert set(p) == {"id", "kind"}, f"{kc['id']} bad prereq entry {p}"
            assert p["kind"] in ("hard", "soft"), f"{kc['id']} bad kind {p['kind']}"
            assert p["id"] in ids, f"{kc['id']} prereq {p['id']} missing"
        assert kc.get("misconception") in errs, f"{kc['id']} misconception not in closed table"


def test_graph_has_hard_and_soft_edges(graph):
    kinds = {p["kind"] for kc in graph["knowledge_points"] for p in prereqs_of(kc)}
    assert kinds == {"hard", "soft"}, f"expected both hard and soft edges, got {kinds}"


def test_graph_covers_full_course_modules(graph):
    mods = {kc.get("module") for kc in graph["knowledge_points"]}
    assert {"极限与连续", "导数与微分", "微分中值定理与导数应用", "不定积分", "定积分及其应用"} <= mods


def test_graph_is_acyclic_and_valid(graph):
    assert validate(graph) == []
    assert_valid(graph)  # 不抛


def test_prereq_points_exist(graph):
    ids = set(kc_index(graph))
    for kc in graph["knowledge_points"]:
        for p in prereqs_of(kc):
            assert p["id"] in ids, f"{kc['id']} prereq {p['id']} missing"


def test_legacy_limits_graph_still_loads():
    legacy = load_graph(DATA / "limits_graph.json")
    assert len(legacy["knowledge_points"]) == 38


def test_cycle_detected():
    bad = {
        "knowledge_points": [
            {"id": "a", "definition": "d", "examples": ["e"], "misconception": "e1",
             "prereqs": [{"id": "b", "kind": "hard"}]},
            {"id": "b", "definition": "d", "examples": ["e"], "misconception": "e1",
             "prereqs": [{"id": "a", "kind": "soft"}]},
        ],
        "errors": [{"id": "e1", "kcs": ["a"]}],
    }
    problems = validate(bad)
    assert any("cycle" in p for p in problems)


def test_missing_example_flagged():
    bad = {
        "knowledge_points": [{"id": "a", "definition": "d", "prereq": [],
                              "misconception": "e1"}],
        "errors": [{"id": "e1", "kcs": ["a"]}],
    }
    assert any("example" in p for p in validate(bad))


def test_unknown_misconception_flagged():
    bad = {
        "knowledge_points": [{"id": "a", "definition": "d", "examples": ["e"],
                              "misconception": "e.free_form"}],
        "errors": [{"id": "e1", "kcs": ["a"]}],
    }
    assert any("misconception" in p for p in validate(bad))


def test_bad_prereq_kind_flagged():
    bad = {
        "knowledge_points": [{"id": "a", "definition": "d", "examples": ["e"],
                              "misconception": "e1",
                              "prereqs": [{"id": "b", "kind": "maybe"}]}],
        "errors": [{"id": "e1", "kcs": ["a"]}],
    }
    assert any("kind" in p for p in validate(bad))


# ── 2.2 错因封闭 ─────────────────────────────────────────────────────────
def test_error_table_closed(graph):
    errs = error_index(graph)
    assert len(errs) >= 10
    assert is_known_error(graph, sorted(errs)[0])
    assert not is_known_error(graph, "e.free_form_hallucination")


def test_every_error_links_known_kcs(graph):
    ids = set(kc_index(graph))
    for eid, e in error_index(graph).items():
        assert e.get("kcs"), f"{eid} links no kc"
        for k in e["kcs"]:
            assert k in ids, f"{eid} links unknown kc {k}"


# ── 2.3 锚集 ─────────────────────────────────────────────────────────────
def _anchors() -> list[dict]:
    return [json.loads(l) for l in ANCHORS.read_text(encoding="utf-8").splitlines() if l.strip()]


def _candidates() -> list[dict]:
    if not CANDIDATES.exists():
        return []
    return [json.loads(l) for l in CANDIDATES.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_anchor_set_size_and_shape():
    rows = _anchors()
    assert len(rows) >= 60, f"need >=60 anchors, got {len(rows)}"
    for r in rows:
        assert set(r) >= {"id", "kc", "error", "prompt", "labelled_by", "label_version"}


def test_all_anchor_labels_are_in_closed_table(graph):
    for r in _anchors() + _candidates():
        assert is_known_error(graph, r["error"]), f"{r['id']} uses unknown label {r['error']}"


def test_anchor_kcs_exist(graph):
    ids = set(kc_index(graph))
    for r in _anchors() + _candidates():
        assert r["kc"] in ids, f"{r['id']} unknown kc {r['kc']}"


def test_anchor_coverage_spans_all_errors(graph):
    covered = {r["error"] for r in _anchors() + _candidates()}
    assert covered == set(error_index(graph)), f"uncovered errors: {set(error_index(graph)) - covered}"


def test_anchor_coverage_of_knowledge_points_at_least_80pct(graph):
    """P1-1 验收：锚集覆盖 ≥80% 知识点（人工 60 条 + 候选锚合计；候选标 llm_candidate 待复核）。"""
    ids = set(kc_index(graph))
    covered = {r["kc"] for r in _anchors() + _candidates()} & ids
    ratio = len(covered) / len(ids)
    assert ratio >= 0.80, f"anchor coverage {ratio:.1%} < 80% ({len(covered)}/{len(ids)})"


def test_candidate_anchors_are_marked_unreviewed():
    cands = _candidates()
    assert cands, "expected candidate anchors for expanded graph"
    for c in cands:
        assert c["labelled_by"] == "llm_candidate"
        assert c["label_version"] == "anchor-v2"
        assert set(c) >= {"id", "kc", "error", "why", "prompt"}


def test_validate_reports_missing_id_without_crash():
    """缺 id 的知识点须作为问题报告，不得在 prereq 循环里 KeyError 崩溃。"""
    bad = {"knowledge_points": [{"definition": "d", "examples": ["e"], "prereq": ["x"]}]}
    probs = validate(bad)
    assert any("no id" in p for p in probs)