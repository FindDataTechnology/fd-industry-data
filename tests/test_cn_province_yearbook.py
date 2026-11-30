"""cn-province-yearbook 解析纯函数测试（无网络，无 xls 依赖）。

夹具取自河南统计年鉴 2025 `4-13 各市城镇非私营单位就业人员平均工资(2024年)`
的真实网格形态：前置标题/英文/单位/多行表头，随后 18 行「市 + 平均工资 + 在岗职工」。
"""
import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
_SPIDER = REPO / "spiders" / "cn-province-yearbook" / "spider.py"


def _load():
    spec = importlib.util.spec_from_file_location("cn_province_yearbook", _SPIDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


yb = _load()


def test_parse_toc_only_wage_anchors():
    html = """
    <ul>
      <li><a href='html/0412.xls'>4-12 各种分组的城镇非私营单位就业人员平均工资(2024年)</a></li>
      <li><a href='html/0413.xls'>4-13 各市城镇非私营单位就业人员平均工资(2024年)</a></li>
      <li><a href='html/0414.xls'>4-14 分行业城镇非私营单位就业人员平均工资(2024年)</a></li>
      <li><a href='html/0401.xls'>4-1 就业人员</a></li>
    </ul>"""
    links = yb.parse_toc(html)
    titles = [l["title"] for l in links]
    assert len(links) == 3
    assert any("0413" in l["href"] for l in links)
    assert all("平均工资" in t for t in titles)


def test_caliber_filters_non_clean_tables():
    assert yb._caliber("各市城镇非私营单位就业人员平均工资(2024年)") == "urban_unit"
    assert yb._caliber("各市城镇私营单位就业人员平均工资") == "urban_private"
    assert yb._caliber("各市城镇非私营单位在岗职工平均工资") == "urban_on_post"
    # 一个市多行 / 非整市口径，一律跳过
    assert yb._caliber("分行业城镇非私营单位就业人员平均工资(2024年)") is None
    assert yb._caliber("各种分组的城镇非私营单位就业人员平均工资(2024年)") is None
    assert yb._caliber("分市城镇非私营单位就业人员平均工资和指数") is None
    assert yb._caliber("按登记注册统计类别和行业分就业人员平均工资") is None


def test_select_tables_picks_one_per_caliber():
    links = [
        {"href": "html/0414.xls", "title": "4-14 分行业城镇非私营单位就业人员平均工资(2024年)"},
        {"href": "html/0413.xls", "title": "4-13 各市城镇非私营单位就业人员平均工资(2024年)"},
        {"href": "html/0416.xls", "title": "4-16 各市城镇私营单位就业人员平均工资"},
    ]
    chosen = yb.select_tables(links)
    assert chosen["urban_unit"]["href"] == "html/0413.xls"
    assert chosen["urban_private"]["href"] == "html/0416.xls"
    assert "urban_on_post" not in chosen


def test_parse_wage_grid_real_shape():
    grid = [
        ["4-13  各市城镇非私营单位就业人员", "", "", ""],
        ["Average Wage ... (2024)", "", "", ""],
        ["", "", "", ""],
        ["单位：元", "", "(yuan)", ""],
        ["地  区", "Region", "平均工资", ""],
        ["", "", "", "#在岗职工"],
        ["", "", "Average", "Staff and"],
        ["", "", "Wages", "Workers"],
        ["郑  州  市", "Zhengzhou", "106674.4579", "110081.0"],
        ["开  封  市", "Kaifeng", "68895.44458", "70178.0"],
        ["济源示范区", "Jiyuan", "79329.87237", "79961.0"],
        ["全省", "", "80000.0", "81000.0"],  # 汇总行须跳过
    ]
    recs = yb.parse_wage_grid(grid, 2024)
    cities = {r["city"]: r["value"] for r in recs}
    assert cities["郑州市"] == pytest.approx(106674.4579)
    assert cities["开封市"] == pytest.approx(68895.44458)
    assert cities["济源示范区"] == pytest.approx(79329.87237)
    assert "全省" not in cities
    assert len(recs) == 3


def test_year_of():
    assert yb._year_of("各市城镇非私营单位就业人员平均工资(2024年)", 2025) == 2024
    assert yb._year_of("各市城镇私营单位就业人员平均工资", 2024) == 2023
