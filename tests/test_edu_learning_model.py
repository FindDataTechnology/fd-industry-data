"""学习者模型契约测试（tasks 1.1–1.5）。"""
from __future__ import annotations

import json

import pytest

from edu_learning.model import (
    Evidence, KCState, LearnerModelError, PRIOR_ALPHA, PRIOR_BETA,
    RULES_VERSION, explain, replay,
)
from edu_learning.store import EvidenceStore

DAY = 86400.0
T0 = 1_760_000_000.0


def ev(kind="attempt", kc="kc.limit.1", correct=True, at=T0, source="q1"):
    return Evidence(kind=kind, kc=kc, correct=correct, at=at, source=source)


# ── 1.1 / 1.2 证据必带 ───────────────────────────────────────────────────
def test_evidence_requires_source_and_kc():
    with pytest.raises(LearnerModelError):
        Evidence(kind="attempt", kc="", correct=True, at=T0, source="q1")
    with pytest.raises(LearnerModelError):
        Evidence(kind="attempt", kc="kc", correct=True, at=T0, source="")


def test_attempt_requires_outcome():
    with pytest.raises(LearnerModelError):
        Evidence(kind="attempt", kc="kc", correct=None, at=T0, source="q1")


def test_bad_kind_and_bad_time_rejected():
    with pytest.raises(LearnerModelError):
        Evidence(kind="guess", kc="kc", correct=True, at=T0, source="q1")
    with pytest.raises(LearnerModelError):
        Evidence(kind="attempt", kc="kc", correct=True, at=0, source="q1")


def test_store_has_no_direct_mastery_write():
    """spec R1：不存在无证据写入掌握度的入口。"""
    store = EvidenceStore.__dict__
    assert not any("set_mastery" in k or "write_mastery" in k for k in store)


# ── 1.3 重放一致 ─────────────────────────────────────────────────────────
def test_replay_is_deterministic_and_order_insensitive():
    evs = [ev(correct=True, at=T0), ev(correct=False, at=T0 + 10, source="q2"),
           ev(kind="hint", correct=None, at=T0 + 5, source="h1")]
    a = replay(evs)
    b = replay(list(reversed(evs)))
    assert a.keys() == b.keys()
    for kc in a:
        assert (a[kc].alpha, a[kc].beta) == (b[kc].alpha, b[kc].beta)


def test_replay_twice_identical_via_store(tmp_path):
    st = EvidenceStore(tmp_path / "ev.jsonl")
    for e in [ev(at=T0), ev(correct=False, at=T0 + 60, source="q2")]:
        st.append("L1", e)
    first = st.export("L1")
    second = st.export("L1")
    assert first == second
    assert first["rules_version"] == RULES_VERSION


# ── 1.4 衰减 ─────────────────────────────────────────────────────────────
def test_decay_moves_toward_prior_and_is_explained():
    evs = [ev(correct=True, at=T0)] * 5
    fresh = replay(evs, at=T0)["kc.limit.1"]
    later = replay(evs, at=T0 + 30 * DAY)["kc.limit.1"]
    assert later.mastery < fresh.mastery
    # 半衰期一周后距离先验应还剩一半
    half = replay(evs, at=T0 + 30 * DAY)["kc.limit.1"]
    gap_fresh = fresh.alpha - PRIOR_ALPHA
    gap_half = half.alpha - PRIOR_ALPHA
    assert 0.45 < (gap_half / gap_fresh) < 0.55


def test_decay_never_below_prior():
    evs = [ev(correct=False, at=T0)]
    far = replay(evs, at=T0 + 3650 * DAY)["kc.limit.1"]
    assert far.beta >= PRIOR_BETA - 1e-9
    assert far.mastery == pytest.approx(PRIOR_ALPHA / (PRIOR_ALPHA + PRIOR_BETA), abs=1e-3)


def test_explain_reports_decay_source():
    evs = [ev(correct=True, at=T0), ev(correct=True, at=T0 + DAY, source="q2")]
    d = explain("kc.limit.1", evs, at=T0 + 5 * DAY)
    assert d["evidence_count"] == 2
    assert d["decay_half_life_days"] == 30.0
    assert d["sources"] == ["q1", "q2"]
    assert d["rules_version"] == RULES_VERSION


def test_hint_does_not_change_mastery():
    base = replay([ev(correct=True)], at=T0)["kc.limit.1"].mastery
    with_hint = replay([ev(correct=True),
                        ev(kind="hint", correct=None, at=T0 + 1, source="h1")], at=T0)["kc.limit.1"]
    assert with_hint.mastery == pytest.approx(base)
    assert with_hint.evidence_count == 2


# ── 1.5 导出与删除 ───────────────────────────────────────────────────────
def test_export_has_all_four_parts(tmp_path):
    st = EvidenceStore(tmp_path / "ev.jsonl")
    st.append("L1", ev(correct=True))
    st.append("L2", ev(correct=False, source="q9"))
    d = st.export("L1")
    assert set(d) == {"learner", "rules_version", "evidence", "state"}
    assert len(d["evidence"]) == 1
    assert d["state"]["kc.limit.1"]["evidence_count"] == 1


def test_delete_removes_only_target(tmp_path):
    st = EvidenceStore(tmp_path / "ev.jsonl")
    st.append("L1", ev())
    st.append("L2", ev(source="q2"))
    assert st.delete("L1") == 1
    assert st.events("L1") == []
    assert len(st.events("L2")) == 1
    # 删除后重新追加仍可用（文件未被写坏）
    st.append("L1", ev(at=T0 + 1))
    assert len(st.events("L1")) == 1


def test_delete_from_missing_file_is_noop(tmp_path):
    assert EvidenceStore(tmp_path / "nope.jsonl").delete("L1") == 0


def test_unknown_learner_state_is_empty(tmp_path):
    st = EvidenceStore(tmp_path / "ev.jsonl")
    assert st.state("ghost") == {}
    assert st.export("ghost")["evidence"] == []
