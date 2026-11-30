"""合成学习者：规则化、确定性的教学闭环模拟。

**为什么是规则而不是 LLM 模拟**：文献（arXiv 2026-11）指出 LLM 扮学生会发生
「能力泄漏」——把成人的推理能力漏进「学生」，结论虚高。规则化学习者没有这个偏差：
它的行为只由掌握度、错因表与策略动作决定，可完全复算。

它测量的是**策略本身**的效果差（同一批学习者、同一批题，只换策略），
不是「真人学到了多少」。任何对外结论都必须带上这句话。
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field

from .graph import error_index, kc_index, load_graph
from .policy import TurnSignals, select_action

#: 策略动作对下一次作答成功率的影响（规则表，可审计地写死在这里）。
ACTION_EFFECT = {
    "probe": 0.10,             # 追问促自我解释，中等提升
    "rephrase": 0.15,          # 换表征，提升最明显
    "worked_example": 0.25,    # 给范例，短期提升最大
    "lower_difficulty": 0.30,  # 降难度，短期提升最大
    "give_answer": 0.40,       # 给答案：当期最高，但不产生持久掌握
}

#: 学生自主做对一次的持久提升。
SELF_OUTPUT_GAIN = 0.05

#: 只有「产生学生自己输出」的动作才真正提升掌握度（抗卸载的核心假设）。
DURABLE_EFFECT = {
    "probe": 0.08,
    "rephrase": 0.06,
    "worked_example": 0.03,
    "lower_difficulty": 0.01,
    "give_answer": 0.0,
}


@dataclass
class SyntheticLearner:
    """一个有掌握度、会犯特定类型错误、会受教学动作影响的虚拟学生。"""

    learner_id: str
    mastery: dict[str, float] = field(default_factory=dict)
    base_prior: float = 0.35
    seed: int = 0
    cap: float = 0.95
    no_progress: int = 0
    fails: int = 0
    action_counts: dict[str, int] = field(default_factory=dict)
    _rng: random.Random = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._rng = random.Random(
            int(hashlib.sha256(f"{self.seed}:{self.learner_id}".encode()).hexdigest()[:8], 16))

    def mastery_of(self, kc: str) -> float:
        return self.mastery.get(kc, self.base_prior)

    def note_progress(self) -> None:
        self.no_progress = 0
        self.fails = 0

    def note_failure(self) -> None:
        self.no_progress += 1
        self.fails += 1

    def record_action(self, action: str) -> None:
        self.action_counts[action] = self.action_counts.get(action, 0) + 1

    def attempt(self, kc: str, bonus: float = 0.0) -> bool:
        p = min(0.97, max(0.02, self.mastery_of(kc) + bonus))
        return self._rng.random() < p

    def apply_lesson(self, kc: str, action: str, *, durable: bool) -> None:
        """一次教学动作后，掌握度按规则变化。durable=False 用于「不产生输出」的动作。"""
        if not durable:
            return
        delta = {"probe": SELF_OUTPUT_GAIN}.get(action, DURABLE_EFFECT[action])
        self.mastery[kc] = min(self.cap, self.mastery_of(kc) + delta)


def always_answer(sig: TurnSignals) -> dict:
    """负例臂：不问青红皂白直接给答案。用来验证测量能分辨好坏策略。"""
    return {"action": "give_answer", "impasse": "help_seeking", "band": "low",
            "frustration": sig.consecutive_no_progress,
            "reason": "negative control: always disclose", "policy_version": "pp/bad"}


def learn_sequence(learner: SyntheticLearner, items: list[dict], *,
                   policy_versions: tuple[str, ...] | None = None,
                   policy=None,
                   rounds: int = 3) -> dict:
    """对同一批题跑 rounds 轮「作答 → 失败则教学 → 重试」，返回最终掌握度。

    每次作答的概率 = 当前掌握度（+ 本轮由教学动作给的临时加成）。
    掌握度的持久提升只在「学生自己做出输出」时发生：
      · 首次作答正确          → +SELF_OUTPUT_GAIN
      · 教学后重试正确        → +DURABLE_EFFECT[action]（give_answer 为 0）
    临时加成只影响当期重试，不进入掌握度——这就是「给答案帮当期不帮掌握」。
    """
    versions = policy_versions or ("pp/v1",)
    for r in range(rounds):
        version = versions[r % len(versions)]
        for item in items:
            kc = item["kc"]
            if learner.attempt(kc):
                learner.apply_lesson(kc, "probe", durable=True)   # 自主做对
                learner.note_progress()
                continue
            learner.note_failure()
            sig = TurnSignals(
                learner_text="", mastery=learner.mastery_of(kc),
                consecutive_no_progress=learner.no_progress,
                attempts_without_success=learner.fails,
            )
            dec = policy(sig) if policy is not None else select_action(sig, version=version)
            action = dec["action"]
            learner.record_action(action)
            # 教学给的是「当期加成」，重试用它
            bonus = ACTION_EFFECT[action]
            if learner.attempt(kc, bonus=bonus):
                if action != "give_answer":
                    learner.mastery[kc] = min(
                        learner.cap, learner.mastery_of(kc) + DURABLE_EFFECT[action])
                learner.note_progress()
            else:
                learner.note_failure()
    return dict(learner.mastery)


def measure(items: list[dict], *, versions: tuple[str, ...], rounds: int,
            learners: int = 40, seed: int = 11,
            extra_policies: dict | None = None) -> dict:
    """同一批合成学习者与题目，只换策略，比较「撤掉策略后」的残留掌握度。"""
    finals: dict[str, list[float]] = {}
    actions: dict[str, dict[str, int]] = {}
    for v in versions:
        acc: list[float] = []
        mix: dict[str, int] = {}
        for i in range(learners):
            L = SyntheticLearner(learner_id=f"L{i}", seed=seed + i)
            learn_sequence(L, items, policy_versions=(v,), rounds=rounds)
            acc.append(sum(L.mastery_of(it["kc"]) for it in items) / len(items))
            for k, n in L.action_counts.items():
                mix[k] = mix.get(k, 0) + n
        finals[v] = acc
        actions[v] = mix
    for name, fn in (extra_policies or {}).items():
        acc, mix = [], {}
        for i in range(learners):
            L = SyntheticLearner(learner_id=f"L{i}", seed=seed + i)
            learn_sequence(L, items, policy=fn, rounds=rounds)
            acc.append(sum(L.mastery_of(it["kc"]) for it in items) / len(items))
            for k, n in L.action_counts.items():
                mix[k] = mix.get(k, 0) + n
        finals[name] = acc
        actions[name] = mix
    return {
        "rounds": rounds,
        "learners": learners,
        "per_version_mean": {v: round(sum(xs) / len(xs), 4) for v, xs in finals.items()},
        "per_version_min_max": {v: [round(min(xs), 4), round(max(xs), 4)]
                                for v, xs in finals.items()},
        "per_version_stdev": {
            v: round((sum((x - sum(xs) / len(xs)) ** 2 for x in xs) / len(xs)) ** 0.5, 4)
            for v, xs in finals.items()},
        "action_mix": actions,
    }


def closed_loop_report(*, rounds: int = 3, learners: int = 40) -> dict:
    """策略对照报告：pp/v1 vs pp/v2（更早换表征），以及 give_answer 反例臂。"""
    graph = load_graph()
    items = [{"kc": k["id"]} for k in graph["knowledge_points"]]
    out = measure(items, versions=("pp/v1", "pp/v2"), rounds=rounds, learners=learners,
                  extra_policies={"give_answer_always": always_answer})
    out["items"] = len(items)
    out["kc_count"] = len(kc_index(graph))
    out["error_count"] = len(error_index(graph))
    out["measurement"] = (
        "合成学习者在固定种子下的最终平均掌握度；`give_answer_always` 是负例臂，"
        "用于证明测量能分辨好坏策略。本读数只比较策略差异，不代表真人学习效果，"
        "不得用于对外效果宣称"
    )
    out["deterministic"] = True
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse
    import json
    import sys

    ap = argparse.ArgumentParser(prog="edu-closed-loop")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--learners", type=int, default=40)
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    rep = closed_loop_report(rounds=args.rounds, learners=args.learners)
    text = json.dumps(rep, ensure_ascii=False, indent=2)
    if args.out:
        from pathlib import Path
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())