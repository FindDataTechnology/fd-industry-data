"""FSRS-6 排程与复习队列契约测试（P1-2）。"""
from __future__ import annotations

import math

import pytest

from edu_learning import fsrs
from edu_learning.model import Evidence
from edu_learning.review import card_states, due_queue

DAY = 86400.0
T0 = 1_780_000_000.0


# ── FSRS-6 公式 ───────────────────────────────────────────────────────────
def test_weights_are_fsrs6_defaults():
    assert len(fsrs.FSRS6_DEFAULT_WEIGHTS) == 21
    assert fsrs.FSRS6_DEFAULT_WEIGHTS[0] == 0.212
    assert fsrs.FSRS6_DEFAULT_WEIGHTS[20] == 0.1542
    assert fsrs.DECAY == pytest.approx(-0.1542)


def test_retrievability_hits_90_percent_at_stability():
    for s in (0.212, 2.3, 30.0, 365.0):
        assert fsrs.retrievability(s, s) == pytest.approx(0.9, abs=1e-6)
    assert fsrs.retrievability(0.0, 10.0) == 1.0
    assert fsrs.retrievability(100.0, 0.0) == 0.0
    assert fsrs.retrievability(10, 5.0) < fsrs.retrievability(1, 5.0)


def test_interval_for_retention_roundtrips():
    for s in (0.212, 2.3, 30.0):
        d = fsrs.interval_days_for_retention(s, 0.9)
        assert fsrs.retrievability(d, s) == pytest.approx(0.9, abs=1e-6)
        assert d == pytest.approx(s, rel=1e-6)


def test_interval_respects_desired_retention_and_cap():
    assert fsrs.interval_days_for_retention(30.0, 0.95) < fsrs.interval_days_for_retention(30.0, 0.8)
    assert fsrs.interval_days_for_retention(10_000.0, 0.9, maximum_interval_days=365.0) == 365.0
    with pytest.raises(ValueError):
        fsrs.interval_days_for_retention(10.0, 1.0)


def test_initial_state_matches_weights():
    w = fsrs.FSRS6_DEFAULT_WEIGHTS
    for g in (1, 2, 3, 4):
        assert fsrs.initial_stability(g) == pytest.approx(w[g - 1])
        assert fsrs.initial_difficulty(g) == pytest.approx(
            min(10.0, max(1.0, w[4] - math.exp(w[5] * (g - 1)) + 1.0)))
    assert fsrs.initial_difficulty(1) > fsrs.initial_difficulty(4)  # 错→难


def test_first_card_and_grade_mapping():
    c = fsrs.first_card(3, T0)
    assert (c.reps, c.lapses, c.last_at) == (1, 0, T0)
    assert c.stability == pytest.approx(2.3065)
    c1 = fsrs.first_card(1, T0)
    assert c1.lapses == 1 and c1.stability == pytest.approx(0.212)
    assert fsrs.grade_of(False) == 1
    assert fsrs.grade_of(True, slow=True) == 2
    assert fsrs.grade_of(True, slow=False) == 3


def test_success_increases_stability_and_failure_reduces_it():
    card = fsrs.first_card(3, T0)
    t1 = T0 + 2 * DAY
    good = fsrs.review_card(card, 3, t1)
    hard = fsrs.review_card(card, 2, t1)
    easy = fsrs.review_card(card, 4, t1)
    again = fsrs.review_card(card, 1, t1)
    assert good.stability > card.stability
    assert easy.stability > good.stability > hard.stability
    assert again.stability <= card.stability
    assert again.lapses == 1 and good.lapses == 0
    assert again.difficulty > card.difficulty
    assert easy.difficulty < good.difficulty < hard.difficulty


def test_difficulty_stays_in_range():
    card = fsrs.first_card(1, T0)  # 初始难度最高
    for i in range(20):
        card = fsrs.review_card(card, 1, T0 + (i + 1) * DAY)
        assert 1.0 <= card.difficulty <= 10.0
    card = fsrs.first_card(4, T0)
    for i in range(20):
        card = fsrs.review_card(card, 4, T0 + (i + 1) * DAY)
        assert 1.0 <= card.difficulty <= 10.0


def test_review_is_deterministic_and_order_sensitive():
    card = fsrs.first_card(3, T0)
    a = fsrs.review_card(card, 3, T0 + DAY)
    b = fsrs.review_card(card, 3, T0 + DAY)
    assert a == b
    # 越晚复习，R 越低，成功后的稳定性增益越大
    early = fsrs.review_card(card, 3, T0 + 0.2 * DAY)
    late = fsrs.review_card(card, 3, T0 + 20 * DAY)
    assert late.stability > early.stability


def test_zero_elapsed_same_day_not_penalised():
    """enableShortTerm=False：同日再次答对不惩罚、也不加稳定（间隔保持）。"""
    card = fsrs.first_card(3, T0)
    same = fsrs.review_card(card, 3, T0)
    assert same.stability == pytest.approx(card.stability)
    assert same.reps == 2


# ── 证据 → 卡片 / 到期队列 ───────────────────────────────────────────────
def ev(kc, correct, at, slow=False, source="q"):
    meta = {"slow": True} if slow else {}
    return Evidence(kind="attempt", kc=kc, correct=correct, at=at, source=source, meta=meta)


def test_card_states_only_uses_attempt_evidence():
    events = [
        ev("lim.intro", True, T0),
        Evidence(kind="hint", kc="lim.intro", correct=None, at=T0 + 1, source="h"),
        Evidence(kind="explanation", kc="lim.intro", correct=None, at=T0 + 2, source="x"),
    ]
    cards = card_states(events)
    assert set(cards) == {"lim.intro"}
    assert cards["lim.intro"]["reps"] == 1
    assert cards["lim.intro"]["stability"] == pytest.approx(2.3065)


def test_slow_correct_maps_to_hard_and_states_are_replayed_in_time_order():
    later = ev("lim.intro", True, T0 + 2 * DAY, slow=True, source="b")
    earlier = ev("lim.intro", True, T0, source="a")
    cards = card_states([later, earlier])
    assert cards["lim.intro"]["reps"] == 2
    # 与按时间顺序手动重放一致
    manual = fsrs.review_card(fsrs.first_card(3, T0), 2, T0 + 2 * DAY)
    assert cards["lim.intro"]["stability"] == pytest.approx(round(manual.stability, 4))


def test_due_queue_sorts_and_filters():
    events = [
        ev("lim.intro", True, T0),                 # due ≈ T0 + 2.3065d
        ev("alg.factor", True, T0 - 10 * DAY),     # 早就到期
    ]
    at = T0 + 5 * DAY
    q = due_queue(events, at)
    assert q["total_cards"] == 2 and q["due_count"] == 2
    assert [r["kc"] for r in q["due"]] == ["alg.factor", "lim.intro"]
    assert q["next_due_at"] is None
    for r in q["due"]:
        assert r["overdue_days"] > 0 and 0 < r["retrievability"] < 1
        assert r["name"]  # 图谱里有名字

    q_early = due_queue(events, T0)  # lim.intro 未到期
    assert q_early["due_count"] == 1 and q_early["due"][0]["kc"] == "alg.factor"
    assert q_early["next_due_at"] == pytest.approx(q["due"][1]["due_at"])

    q_lim = due_queue(events, at, limit=1)
    assert len(q_lim["due"]) == 1 and q_lim["due_count"] == 2


def test_due_queue_respects_desired_retention():
    events = [ev("lim.intro", True, T0)]
    q = due_queue(events, T0 + 1.5 * DAY, desired_retention=0.9, maximum_interval_days=365)
    assert q["due_count"] == 0  # 按 90% 保留率，间隔 ≈ 2.3 天
    q2 = due_queue(events, T0 + 1.5 * DAY, desired_retention=0.95)
    assert q2["due_count"] == 1  # 更高保留率 → 更早到期


def test_multi_review_sequence_extends_interval():
    t = T0
    events = []
    for i, delta in enumerate((0, 2.5, 8, 30)):
        if i:
            t += delta * DAY
        events.append(ev("lim.intro", True, t, source=f"q{i}"))
    cards = card_states(events)
    c = cards["lim.intro"]
    assert c["reps"] == 4 and c["lapses"] == 0
    assert c["stability"] > 30  # 多轮成功复习后稳定性显著变长
    assert fsrs.due_at(fsrs.CardState(c["stability"], c["difficulty"], c["last_at"])) > t + 30 * DAY