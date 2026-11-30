"""知识点图谱、错因封闭性与锚集的契约测试（tasks 2.x）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from edu_learning.graph import (
    DATA, GraphError, assert_valid, error_index, is_known_error, kc_index,
    load_graph, validate,
)

ANCHORS = DATA / "anchors.jsonl"


@pytest.fixture(scope="module")
def graph():
    return load_graph()


# ── 2.1 图谱 ─────────────────────────────────────────────────────────────
def test_graph_has_enough_kcs(graph):
    kcs = graph["knowledge_points"]
    assert 30 <= len(kcs) <= 50, f"expected 30–50 knowledge points, got {len(kcs)}"


def test_every_kc_has_definition_and_example(graph):
    for kc in graph["knowledge_points"]:
        assert kc.get("definition"), f"{kc['id']} missing definition"
        assert kc.get("examples"), f"{kc['id']} missing example"


def test_graph_is_acyclic_and_valid(graph):
    assert validate(graph) == []
    assert_valid(graph)  # 不抛


def test_prereq_points_exist(graph):
    ids = set(kc_index(graph))
    for kc in graph["knowledge_points"]:
        for pre in kc.get("prereq") or []:
            assert pre in ids, f"{kc['id']} prereq {pre} missing"


def test_cycle_detected():
    bad = {
        "knowledge_points": [
            {"id": "a", "definition": "d", "examples": ["e"], "prereq": ["b"]},
            {"id": "b", "definition": "d", "examples": ["e"], "prereq": ["a"]},
        ],
        "errors": [{"id": "e1", "kcs": ["a"]}],
    }
    problems = validate(bad)
    assert any("cycle" in p for p in problems)


def test_missing_example_flagged():
    bad = {
        "knowledge_points": [{"id": "a", "definition": "d", "prereq": []}],
        "errors": [{"id": "e1", "kcs": ["a"]}],
    }
    assert any("example" in p for p in validate(bad))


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


def test_anchor_set_size_and_shape():
    rows = _anchors()
    assert len(rows) >= 60, f"need >=60 anchors, got {len(rows)}"
    for r in rows:
        assert set(r) >= {"id", "kc", "error", "prompt", "labelled_by", "label_version"}


def test_all_anchor_labels_are_in_closed_table(graph):
    for r in _anchors():
        assert is_known_error(graph, r["error"]), f"{r['id']} uses unknown label {r['error']}"


def test_anchor_kcs_exist(graph):
    ids = set(kc_index(graph))
    for r in _anchors():
        assert r["kc"] in ids, f"{r['id']} unknown kc {r['kc']}"


def test_anchor_coverage_spans_all_errors(graph):
    covered = {r["error"] for r in _anchors()}
    assert covered == set(error_index(graph)), f"uncovered errors: {set(error_index(graph)) - covered}"

def test_validate_reports_missing_id_without_crash():
    """缺 id 的知识点须作为问题报告，不得在 prereq 循环里 KeyError 崩溃。"""
    bad = {"knowledge_points": [{"definition": "d", "examples": ["e"], "prereq": ["x"]}]}
    probs = validate(bad)
    assert any("no id" in p for p in probs)
