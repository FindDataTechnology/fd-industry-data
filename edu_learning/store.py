"""证据库：只追加的证据日志 + 由日志派生状态。

没有「直接设掌握度」的入口——这是 learner-model spec 的硬要求。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from .model import Evidence, KCState, RULES_VERSION, explain, replay


class EvidenceStore:
    """JSONL 追加式证据库。派生状态永远是 replay(log)，不单独存。"""

    def __init__(self, path: Path):
        self.path = Path(path)

    # ── 写 ────────────────────────────────────────────────────────────────
    def append(self, learner_id: str, ev: Evidence) -> None:
        if not learner_id:
            raise ValueError("learner_id is required")
        rec = {
            "learner": learner_id, "kind": ev.kind, "kc": ev.kc,
            "correct": ev.correct, "at": ev.at, "source": ev.source,
            "meta": ev.meta, "rules": RULES_VERSION, "digest": ev.digest(),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")

    # ── 读 ────────────────────────────────────────────────────────────────
    def events(self, learner_id: str) -> list[Evidence]:
        if not self.path.exists():
            return []
        out: list[Evidence] = []
        for line in self.path.read_text(encoding="utf-8").split("\n"):
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            if rec.get("learner") != learner_id:
                continue
            out.append(Evidence(
                kind=rec["kind"], kc=rec["kc"], correct=rec.get("correct"),
                at=float(rec["at"]), source=rec["source"], meta=rec.get("meta") or {},
            ))
        return out

    def state(self, learner_id: str, at: float | None = None) -> dict[str, KCState]:
        return replay(self.events(learner_id), at=at)

    def explain_kc(self, learner_id: str, kc: str, at: float | None = None) -> dict:
        return explain(kc, self.events(learner_id), at=at)

    # ── 导出与删除（learner-model spec R4）───────────────────────────────
    def export(self, learner_id: str) -> dict:
        evs = self.events(learner_id)
        states = self.state(learner_id)
        return {
            "learner": learner_id,
            "rules_version": RULES_VERSION,
            "evidence": [
                {"kind": e.kind, "kc": e.kc, "correct": e.correct,
                 "at": e.at, "source": e.source, "meta": e.meta}
                for e in sorted(evs, key=lambda x: (x.at, x.digest()))
            ],
            "state": {
                kc: {"mastery": round(st.mastery, 6), "alpha": round(st.alpha, 6),
                     "beta": round(st.beta, 6), "evidence_count": st.evidence_count}
                for kc, st in sorted(states.items())
            },
        }

    def delete(self, learner_id: str) -> int:
        """物理删除该学习者全部证据行；返回删除条数。"""
        if not self.path.exists():
            return 0
        kept, removed = [], 0
        for line in self.path.read_text(encoding="utf-8").split("\n"):
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("learner") == learner_id:
                removed += 1
                continue
            kept.append(line)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
        tmp.replace(self.path)
        return removed
