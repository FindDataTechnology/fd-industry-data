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


def test_parse_by_industry_total_column():
    # 山东 4-8 形态：行=市，列=行业且含「总计」列 → 取总计列
    grid = [
        ["4-8  各市按行业分...", "", "", ""],
        ["单位:元", "", "", ""],
        ["地  区", "Region", "总 计\nTot", "农、林、\n牧、渔业"],
        ["全    省", "Total", "108130.75", "75173.06"],   # 汇总行跳过
        ["济 南 市", "Jinan", "130346.96", "106272.28"],
        ["青 岛 市", "Qingdao", "129816.09", "93605.34"],
    ]
    recs = yb.parse_wage_grid(grid, 2024)
    got = {r["city"]: r["value"] for r in recs}
    assert got == {"济南市": pytest.approx(130346.96), "青岛市": pytest.approx(129816.09)}


def test_parse_transposed_total_row():
    # 青海 4-11 形态：行=行业、列=市，合计行给出各市全行业值
    grid = [
        ["4-11 分行业分地区...", "", "", "", ""],
        ["项    目", "Item", "", "", ""],
        ["", "", "全 省", "西宁", "海东"],
        ["", "", "Province", "Xining", "Haidong"],
        ["合计", "Total", "122787", "122139.8", "113567.0"],   # 全省列跳过
        ["农林牧渔业", "Agriculture", "50330", "61499.67", "51000.41"],
        ["采矿业", "Mining", "198977", "140034.1", "43306.24"],
    ]
    recs = yb.parse_wage_grid(grid, 2024)
    got = {r["city"]: r["value"] for r in recs}
    assert got == {"西宁": pytest.approx(122139.8), "海东": pytest.approx(113567.0)}


def test_year_series_takes_target_year_column():
    # 城市为行、年份为列（四川 4-12 / 河南 4-16 私营）：取 data_year 列，不取首列
    grid = [
        ["4-12 各市(州)城镇非私营...", "", "", ""],
        ["市(州)", "Region", "2014", "2024"],
        ["全  省", "Sichuan", "52555", "110000"],   # 汇总行跳过
        ["成都市", "Chengdu", "59827", "120000"],
        ["绵阳市", "Mianyang", "45000", "98000"],
    ]
    recs = yb.parse_wage_grid(grid, 2024)
    got = {r["city"]: r["value"] for r in recs}
    assert got == {"成都市": 120000.0, "绵阳市": 98000.0}
    assert all(r["year"] == 2024 for r in recs)


def test_year_series_rejects_headcount_block():
    # 贵州 25-3 人数块（万人，<1万）须被量级剔除，只留工资块
    grid = [
        ["25-3 各市(州)...", "", "", ""],
        ["市(州)名称", "City", "2023", "2024"],
        ["贵阳市", "Guiyang", "86.04", "90.23"],       # 人数行（万人）
        ["六盘水市", "Liupanshui", "25.18", "25.64"],
        ["贵阳市", "Guiyang", "118000", "121000"],     # 工资行（元）
        ["六盘水市", "Liupanshui", "98000", "101000"],
    ]
    recs = yb.parse_wage_grid(grid, 2024)
    got = {r["city"]: r["value"] for r in recs}
    assert got == {"贵阳市": 121000.0, "六盘水市": 101000.0}
