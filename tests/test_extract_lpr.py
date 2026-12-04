"""`extract_lpr.py` 的判据回归（2026-11-14 立）。

四条判据，每条都对应一个会静默出错的形态：

1. **双节奏连续性**：这条源 2019-08 前日频、之后月频。用日频的 5 天阈值会把整条月频
   序列判成"不连续"（23 个点的月频序列相邻间隔 28–35 天）⇒ 阈值必须是 45 天，且
   **要能拒掉真正的洞**（缺两个月 = 60+ 天）。
2. **两个时代都要写，但按月折叠**：改革前的日频 1Y 与改革后的月度 1Y+5Y 是同一条 LPR 的历史，
   重跑不得把日频历史逐日重插。**每月折叠为最接近 20 号的一行**，与 LPR 5Y 对齐。
3. **5Y 起点晚**：`LPR5Y` 只在 2019-08-20 之后存在；判据按各自曲线独立计期数，
   不能被 1Y 的 713 期掩盖（同一个 payload，两条曲线各判各的）。
4. **SQL 里不许有裸 `'%'`**：psycopg2 会当占位符（参数少一位 ⇒ IndexError），
   而单测里的 psycopg2 是替身模块，永远测不出运行期这一层。
"""
import importlib.util
import types
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "extract_lpr.py"


@pytest.fixture(scope="module")
def mod():
    import sys
    sys.modules.setdefault("psycopg2", types.ModuleType("psycopg2"))
    sys.path.insert(0, str(SCRIPT.parent))   # _semextract 是同目录模块
    spec = importlib.util.spec_from_file_location("extract_lpr", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _monthly(n: int, start=(2020, 1, 20)) -> list[str]:
    """每月的 20 日（模拟 2019-08 改革后的节奏）。"""
    out, y, mo = [], start[0], start[1]
    for _ in range(n):
        out.append(f"{y}-{mo:02d}-20")
        y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    return out


def _payloads(days, curves, value=3.5, scraped="2026-11-14T10:57:43+00:00"):
    return [{"curve": c, "date": d, "value": value, "unit": "%",
             "source": "chinamoney-lpr", "scraped_at": scraped}
            for d in days for c in curves]


def test_monthly_cadence_passes_the_45_day_threshold(mod):
    """月频 24 期（相邻 28–31 天）必须过闸——这是本源的主形态。

    同批的 `LPR5Y` 在这份 payload 里根本不存在（2019-08-20 之前它本就不存在），
    所以 `skips` 里会有一条「本轮 payload 里没有这条曲线」，那些**事实**不是闸的判定，
    与「仅 N 期」必须分开写。
    """
    days = _monthly(24)
    rows = mod.build_rows(mod.collect(_payloads(days, ["LPR1Y"]))[0], [], skips := {})
    assert len(rows) == 24
    assert set(skips) == {"LPR_5Y"}
    assert "没有这条曲线" in skips["LPR_5Y"] and "让闸" not in skips["LPR_5Y"]
    assert {c for c, _d, _v in rows} == {"LPR_1Y"}
    # 每行日期均为 20 号
    assert all(d.endswith("-20") for _c, d, _v in rows)


def test_daily_era_and_monthly_era_both_written(mod):
    """改革前日频 + 改革后月频 → 每月折叠为 1 行（最接近 20 号），共 25 月。

    真实历史：日频 2019-08-01..19，2019-08-20 起月报。构造包含 20 号的日频段，
    折叠后 2019-08 保留 2019-08-20，后续 24 个月各 1 行 → 共 25 行。
    """
    daily = [f"2019-08-{d:02d}" for d in range(1, 26)]      # 2019-08-01..25（含 20 号）
    days = daily + _monthly(24, start=(2019, 9, 20))
    rows = mod.build_rows(mod.collect(_payloads(days, ["LPR1Y"]))[0], [], skips := {})
    assert len(rows) == 25, f"期望 25 月，实际 {len(rows)}"
    assert set(skips) == {"LPR_5Y"}
    # 2019-08 必须是 20 号，后续每月 20 号
    dates = [d for _c, d, _v in rows]
    assert dates[0] == "2019-08-20"
    assert all(d.endswith("-20") for d in dates)


def test_long_gap_is_rejected(mod):
    """缺三个月（间隔 90 天）⇒ 不写，理由点名断点。

    起点必须够长：24 期里挖掉 3 期只剩 21 期，会先撞上「<24 期」那道闸，
    测不到断档判据（第一版就是这么假通过的）。
    """
    days = _monthly(30)
    broken = [d for i, d in enumerate(days) if not 10 <= i < 13]
    rows = mod.build_rows(mod.collect(_payloads(broken, ["LPR1Y"]))[0], [], skips := {})
    assert rows == []
    assert any("相隔" in v for v in skips.values())


def test_short_window_is_held_back(mod):
    """<24 月 ⇒ 一条都不写。"""
    rows = mod.build_rows(mod.collect(_payloads(_monthly(12), ["LPR1Y"]))[0], [], skips := {})
    assert rows == []
    assert "让闸按住" in skips["LPR_1Y"]
    assert "没有这条曲线" in skips["LPR_5Y"]


def test_each_curve_judged_independently(mod):
    """同一 payload 里 1Y 够 24 月、5Y 只有 12 月 ⇒ 只写 1Y（互相不能顶替）。"""
    data, _ = mod.collect(_payloads(_monthly(24), ["LPR1Y"]) +
                          _payloads(_monthly(12, start=(2025, 1, 20)), ["LPR5Y"]))
    rows = mod.build_rows(data, [], skips := {})
    assert {c for c, _d, _v in rows} == {"LPR_1Y"}
    assert "LPR_5Y" in skips


def test_unknown_curve_goes_to_not_mapped(mod):
    days = _monthly(24)
    data, others = mod.collect(_payloads(days, ["LPR1Y"]) + _payloads(days, ["LPR_OLD"]))
    rows = mod.build_rows(data, [], {})
    assert others == {"LPR_OLD"} and len(rows) == 24


def test_value_out_of_bounds_is_fatal(mod):
    with pytest.raises(SystemExit) as ei:
        mod.build_rows(mod.collect(_payloads(_monthly(24), ["LPR1Y"], value=350.0))[0], [], {})
    assert "值域" in str(ei.value)


def test_latest_scraped_at_wins(mod):
    days = _monthly(24)
    old = _payloads(days, ["LPR1Y"], value=3.0, scraped="2026-11-14T01:00:00+00:00")
    new = _payloads(days, ["LPR1Y"], value=3.5, scraped="2026-11-14T09:00:00+00:00")
    rows = mod.build_rows(mod.collect(old + new)[0], [], {})
    assert {v for _c, _d, v in rows} == {"3.5"}


def test_sql_has_no_bare_percent_literal(mod):
    """只扫 SQL 行（含 VALUES / template= / INSERT），不扫散文。"""
    import inspect
    import re
    bad = []
    for i, line in enumerate(inspect.getsource(mod).splitlines(), 1):
        s = line.lstrip()
        if s.startswith("#") or not re.search(r"VALUES|template=|INSERT", line):
            continue
        if re.search(r"%(?!s)", line.split("#")[0]):
            bad.append(f"{i}: {s}")
    assert not bad, "SQL 里有裸 '%'（psycopg2 会当占位符，改走绑定参数）：\n" + "\n".join(bad)


def test_monthly_collapse_negative_arm(mod, monkeypatch):
    """2017-01..2017-03 每天一个点 → 每月折叠成 1 行（共 3 行），不是 ~90 行。

    使用 monkeypatch 临时降低 MIN_PERIODS 以绕过 24 月门槛，验证折叠逻辑本身。
    """
    days = [f"2017-{m:02d}-{d:02d}" for m in (1, 2, 3) for d in range(1, 29)]
    monkeypatch.setattr(mod, "MIN_PERIODS", 3)
    rows = mod.build_rows(mod.collect(_payloads(days, ["LPR1Y"]))[0], [], skips := {})
    assert len(rows) == 3
    assert {d for _c, d, _v in rows} == {"2017-01-20", "2017-02-20", "2017-03-20"}