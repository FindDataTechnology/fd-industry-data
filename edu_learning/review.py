"""从证据日志派生 FSRS 复习卡与到期队列。

派生规则（纯函数、可复算）：
- 只认 `kind == "attempt"` 的证据（错因/提示等不是记忆强度证据）；
- 证据按 (at, digest) 排序后逐条喂给 FSRS：首条建卡，之后逐次 review；
- 评级映射：错=Again，对但慢（meta.slow）=Hard，对且不慢=Good；
- 到期 = due_at <= at（到期队列按到期时间升序，最久未复习的排前面）。
"""
from __future__ import annotations

from typing import Iterable

from . import fsrs
from .graph import kc_index, load_graph
from .model import Evidence
from .policy import load_review_params


def card_states(events: Iterable[Evidence], *, desired_retention: float | None = None,
                maximum_interval_days: float | None = None) -> dict[str, dict]:
    """把证据流重放成每个知识点的 FSRS 卡状态（含 due_at）。"""
    rp = load_review_params()
    keep = float(rp["desired_retention"]) if desired_retention is None else desired_retention
    max_days = float(rp["maximum_interval_days"]) if maximum_interval_days is None else maximum_interval_days

    attempts = [e for e in events if e.kind == "attempt" and e.correct is not None]
    ordered = sorted(attempts, key=lambda e: (e.at, e.digest()))
    cards: dict[str, fsrs.CardState] = {}
    for ev in ordered:
        grade = fsrs.grade_of(bool(ev.correct), bool((ev.meta or {}).get("slow")))
        if ev.kc not in cards:
            cards[ev.kc] = fsrs.first_card(grade, ev.at)
        else:
            cards[ev.kc] = fsrs.review_card(cards[ev.kc], grade, ev.at)

    out: dict[str, dict] = {}
    for kc, card in cards.items():
        out[kc] = {
            "stability": round(card.stability, 4),
            "difficulty": round(card.difficulty, 4),
            "reps": card.reps,
            "lapses": card.lapses,
            "last_at": card.last_at,
            "due_at": round(fsrs.due_at(card, keep, max_days), 2),
        }
    return out


def due_queue(events: Iterable[Evidence], at: float, *, limit: int | None = None,
              desired_retention: float | None = None,
              maximum_interval_days: float | None = None) -> dict:
    """到期队列：due_at <= at 的知识点，按 due_at 升序（最久到期在前）。"""
    rp = load_review_params()
    keep = float(rp["desired_retention"]) if desired_retention is None else desired_retention
    max_days = float(rp["maximum_interval_days"]) if maximum_interval_days is None else maximum_interval_days
    cards = card_states(events, desired_retention=keep, maximum_interval_days=max_days)
    names = {k["id"]: k.get("name", k["id"]) for k in (load_graph().get("knowledge_points") or [])}

    due, future = [], []
    for kc, c in cards.items():
        rec = dict(c)
        rec["kc"] = kc
        rec["name"] = names.get(kc, kc)
        if c["due_at"] <= at:
            rec["overdue_days"] = round((at - c["due_at"]) / 86400.0, 2)
            rec["retrievability"] = round(
                fsrs.retrievability((at - c["last_at"]) / 86400.0, c["stability"]), 4)
            due.append(rec)
        else:
            future.append(rec)
    due.sort(key=lambda r: (r["due_at"], r["kc"]))
    future.sort(key=lambda r: (r["due_at"], r["kc"]))
    shown = due if limit is None else due[:max(0, int(limit))]
    return {
        "at": at,
        "due_count": len(due),
        "total_cards": len(cards),
        "due": shown,
        "next_due_at": future[0]["due_at"] if future else None,
        "desired_retention": keep,
        "maximum_interval_days": max_days,
    }