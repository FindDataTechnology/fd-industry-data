"""FSRS-6 间隔重复排程（纯函数、可复算）。

公式与默认权重取自 open-spaced-repetition 的 FSRS-6（ts-fsrs / py-fsrs 默认 21 权重，
含可训练遗忘曲线衰减 w20=0.1542）。本文件只做排程，不碰证据存储。

简化约定（写清楚，便于审计）：
- 只做「日级」模型：enableShortTerm=False（不使用同日稳定性短时项 w17–w19）；
- 评级映射：Again(1)=答错；Hard(2)=答对但慢（evidence.meta.slow）；Good(3)=答对且不慢；
  Easy(4) 暂不用（没有「学生自评轻松」的证据来源）；
- 不做 fuzz：同输入必得同输出，可复算；
- 间隔按天为单位的小数（Again 首卡约 0.21 天），上限用 maximum_interval_days 截断。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

#: FSRS-6 默认 21 权重（w0..w20）——来自 py-fsrs / ts-fsrs 默认参数（核对 2026-12-25）。
FSRS6_DEFAULT_WEIGHTS = (
    0.212, 1.2931, 2.3065, 8.2956, 6.4133, 0.8334, 3.0194, 0.001,
    1.8722, 0.1666, 0.796, 1.4835, 0.0614, 0.2629, 1.6483, 0.6014,
    1.8729, 0.5425, 0.0912, 0.0658, 0.1542,
)

#: 遗忘曲线参数：R(t,S) = (1 + FACTOR·t/S)^DECAY；w20 使 R(S,S)=0.9。
DECAY = -FSRS6_DEFAULT_WEIGHTS[20]
FACTOR = 0.9 ** (1.0 / DECAY) - 1.0

S_MIN, S_MAX = 0.001, 36500.0
D_MIN, D_MAX = 1.0, 10.0

GRADES = (1, 2, 3, 4)  # 1 Again / 2 Hard / 3 Good / 4 Easy


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def retrievability(elapsed_days: float, stability: float) -> float:
    """经过 elapsed_days 天后的可召回概率 R（0–1）。"""
    if stability <= 0:
        return 0.0
    return (1.0 + FACTOR * max(0.0, elapsed_days) / stability) ** DECAY


def interval_days_for_retention(stability: float, desired_retention: float = 0.9,
                                maximum_interval_days: float = 365.0) -> float:
    """按目标保留率 desired_retention 求下次复习间隔（天）。"""
    if not 0.0 < desired_retention < 1.0:
        raise ValueError("desired_retention must be in (0,1)")
    raw = stability / FACTOR * (desired_retention ** (1.0 / DECAY) - 1.0)
    return min(max(raw, 1e-6), float(maximum_interval_days))


def initial_stability(grade: int) -> float:
    return _clamp(FSRS6_DEFAULT_WEIGHTS[grade - 1], S_MIN, S_MAX)


def initial_difficulty(grade: int) -> float:
    w = FSRS6_DEFAULT_WEIGHTS
    return _clamp(w[4] - math.exp(w[5] * (grade - 1)) + 1.0, D_MIN, D_MAX)


@dataclass(frozen=True)
class CardState:
    """一张复习卡（某个知识点的记忆状态）。"""
    stability: float       # 记忆稳定性（天，R 降到 90% 所需天数）
    difficulty: float      # 难度 1–10
    last_at: float         # 上次作答 epoch 秒
    reps: int = 1
    lapses: int = 0


def first_card(grade: int, at: float) -> CardState:
    """新卡的第一次作答：S0(G)=w[G−1]，D0(G)=w4−e^{w5(G−1)}+1。"""
    return CardState(
        stability=initial_stability(grade),
        difficulty=initial_difficulty(grade),
        last_at=float(at),
        reps=1,
        lapses=1 if grade == 1 else 0,
    )


def review_card(card: CardState, grade: int, at: float) -> CardState:
    """按 FSRS-6 更新：难度带均值回归，稳定性按成功/遗忘分支更新。"""
    w = FSRS6_DEFAULT_WEIGHTS
    elapsed = max(0.0, (at - card.last_at) / 86400.0)
    r = retrievability(elapsed, card.stability)
    d, s = card.difficulty, card.stability

    # 难度：ΔD=−w6(G−3)，阻尼 (10−D)/9，再向 D0(4) 均值回归
    delta_d = -w[6] * (grade - 3)
    d_star = d + delta_d * (10.0 - d) / 9.0
    d_new = _clamp(w[7] * initial_difficulty(4) + (1.0 - w[7]) * d_star, D_MIN, D_MAX)

    if grade == 1:
        # 遗忘后稳定性（C=S：enableShortTerm=False）
        s_f = (w[11] * (d ** (-w[12])) * ((s + 1.0) ** w[13] - 1.0)
               * math.exp(w[14] * (1.0 - r)))
        s_new = min(s_f, s)
    else:
        h = w[15] if grade == 2 else 1.0
        e = w[16] if grade == 4 else 1.0
        s_new = s * (1.0 + math.exp(w[8]) * (11.0 - d) * (s ** (-w[9]))
                     * (math.exp(w[10] * (1.0 - r)) - 1.0) * h * e)

    return CardState(
        stability=_clamp(s_new, S_MIN, S_MAX),
        difficulty=d_new,
        last_at=float(at),
        reps=card.reps + 1,
        lapses=card.lapses + (1 if grade == 1 else 0),
    )


def grade_of(correct: bool, slow: bool = False) -> int:
    """作答证据 → FSRS 评级：错=Again，对但慢=Hard，对且不慢=Good。"""
    if not correct:
        return 1
    return 2 if slow else 3


def due_at(card: CardState, desired_retention: float = 0.9,
           maximum_interval_days: float = 365.0) -> float:
    """到期时刻（epoch 秒）= 上次作答 + 间隔天数。"""
    days = interval_days_for_retention(card.stability, desired_retention, maximum_interval_days)
    return card.last_at + days * 86400.0