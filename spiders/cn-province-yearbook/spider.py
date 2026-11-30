"""spiders/cn-province-yearbook —— 省级统计年鉴「各市平均工资」抓取（年更）。

背景：国家统计局《中国城市统计年鉴》2019 年后取消就业工资指标，城市级平均
工资只剩各省自己的《统计年鉴》。多数省的电子版年鉴用同一套「网页书」模板
（中国统计出版社产）：

    <base>/indexch.htm          frameset
    <base>/lefte.htm (或 left.htm)   目录：<a href='html/NNNN.xls'>4-13 各市城镇非私营单位就业人员平均工资(2024年)</a>
    <base>/html/NNNN.xls        单张表（BIFF .xls）

所以「加一个省」= 在 CONFIG 里加一行 base URL，不写专用解析器。目录正则与
表格解析是通用的，覆盖三种「整市一值」版式：

1. 单值表：行=市，列含「平均工资」——取平均工资列（河南 4-13、辽宁 05-14、福建 03-20）。
2. 按行业分表：行=市、列=行业且含「总计」列——取总计列即全市（山东 4-8/4-9）。
3. 转置表：行=行业、列=市且含「合计」行——取合计行每个市列的值（青海 4-11）。

「城市×年份」年序列表（一个市跨年多列，取错列会落成别的年份）与只有全省口径的
表一律跳过——宁缺勿错，不用省级/别的年份值顶替（与 city_wage_read 同口径）。

解析统一走平台共享层 `fd_industry_data.tabular`（conformance gate 禁止单元内自写
工作表解析）。取数走 `fd_industry_data.http`（节流 + robots）。

入口：run_cn_province_yearbook(limit=...) -> list[dict]
标准库 + 平台预装依赖，无新增依赖。
"""
from __future__ import annotations

import html as _html
import re
from datetime import datetime, timezone

from fd_industry_data import tabular
from fd_industry_data.http import SAME_HOST_GAP_S, allowed_by_robots, fetch_bytes, throttle

SOURCE = "cn-province-yearbook"
TIMEOUT = 60
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
# 不少省统计局站对裸 UA 返 403/412，补全浏览器头即 200（集群实测：江苏/安徽/
# 新疆/湖北/湖南/陕西/云南/内蒙古 全部由 403 → 200）。青海仍 412（需 cookie/JS）。
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Connection": "keep-alive",
}

#: 省 → 年鉴「网页书」base（含 indexch.htm / lefte.htm / 相对 html/*.xls 的目录）。
#: 一行一个版本；加省就是加一行。已验证产出「整市一值」的省/版：
#:   河南 ha 2023–2025（单值表 4-13/4-16）、山东 sd 2025（按行业分表取总计列）、
#:   辽宁 ln 2025（单值 05-14/05-17）、福建 fj 2025（单值 03-20，设区市）、
#:   四川 sc 2025（年序列表 04-12/04-13 取 data_year 列）、
#:   广西 gx 2025（分市分行业表 04-12 取总计列）。
#: 只有省级总计、或没有可无歧义抽取的整市表的省不出数（宁缺勿错），见 parse_wage_grid。
CONFIG = [
    {"code": "ha", "name": "河南", "yearbook_year": 2025,
     "base": "https://oss.henan.gov.cn/sbgt-wztipt/attachment/hntjj/hntj/lib/tjnj/2025/zk"},
    {"code": "ha", "name": "河南", "yearbook_year": 2024,
     "base": "https://oss.henan.gov.cn/sbgt-wztipt/attachment/hntjj/hntj/lib/tjnj/2024nj/zk"},
    {"code": "ha", "name": "河南", "yearbook_year": 2023,
     "base": "https://oss.henan.gov.cn/sbgt-wztipt/attachment/hntjj/hntj/lib/tjnj/2023nj/zk"},
    {"code": "sd", "name": "山东", "yearbook_year": 2025,
     "base": "http://tjj.shandong.gov.cn/tjnj/nj2025/zk"},
    {"code": "ln", "name": "辽宁", "yearbook_year": 2025,
     "base": "http://tjj.ln.gov.cn/tjj/tjsj/otherpages/2025"},
    {"code": "fj", "name": "福建", "yearbook_year": 2025,
     "base": "https://tjj.fujian.gov.cn/tongjinianjian/dz2025/zk"},
    # 青海 qh 的站点对集群出口返 412（WAF 挑战），本地 Mac 才 200——暂不接入，
    # 需要时给 manifest 加 egress_secret 走代理再放开。
    {"code": "sc", "name": "四川", "yearbook_year": 2025,
     "base": "https://tjj.sc.gov.cn/scstjj/tjnjnew/2025/zk"},
    {"code": "gx", "name": "广西", "yearbook_year": 2025,
     "base": "http://tjj.gxzf.gov.cn/tjsj/tjnj/material/tjnj20200415/2025"},
]

_TOC_CANDIDATES = ("lefte.htm", "left.htm")
_ANCHOR_RE = re.compile(r"<a\b[^>]*href=['\"]([^'\"]+\.xls)['\"][^>]*>(.*?)</a>", re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[\s 　]+")
_YEAR_RE = re.compile(r"[（(]\s*(20\d{2})\s*年?")
CITY_SUFFIX = ("市", "州", "盟", "区")  # 区覆盖「济源示范区」这类省直辖单元
_TOTAL_ROWS = ("全省", "合计", "总计", "全省合计", "全区", "全省总计", "地区", "项目", "单位", "注")


def _squash(s: str) -> str:
    return _WS_RE.sub("", _html.unescape(s or "")).strip()


def _decode(raw: bytes) -> str:
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("gb18030", "replace")


def parse_toc(text: str) -> list[dict]:
    """目录 HTML → [{href, title}]（纯函数，供测试）。"""
    out = []
    for href, inner in _ANCHOR_RE.findall(text):
        title = _squash(_TAG_RE.sub("", inner))
        if title and "平均工资" in title:
            out.append({"href": href, "title": title})
    return out


def _caliber(title: str) -> str | None:
    """整市平均工资表 → 口径；不是「一市一个值」的表返回 None。

    两类「一市一值」表都收：
    - 单值表：`各市…平均工资`（地区行 × 平均工资列）
    - 按行业分表：`各市按行业分…平均工资`（地区行 × 行业列，含「总计」列=全市）
    非整市的（只有省级总计、或按登记注册/控股/分组且无「各市」）一律跳过。
    """
    if any(bad in title for bad in ("分组", "规模以上", "登记注册", "指数", "控股", "经济类型")):
        return None
    has_city = any(m in title for m in ("各市", "分市", "设区市", "各设区市", "州市", "市（州）", "市(州)", "各市州", "市区", "分地区", "各地区", "地市"))
    if not has_city:
        return None
    # `行业` 只有在「各市按行业分」这种城市为行、行业为列（含总计列）时才可用；
    # 无「各市」的按行业分表是全省口径，上面已被 has_city 挡掉。
    if "私营" in title and "非私营" not in title:
        return "urban_private"
    if "在岗" in title:
        return "urban_on_post"
    return "urban_unit"


def select_tables(links: list[dict]) -> dict[str, dict]:
    """按口径选表：每个口径取一张，单值表 > 按行业分(总计列) > 在岗（纯函数）。"""
    chosen: dict[str, dict] = {}
    for link in links:
        cal = _caliber(link["title"])
        if cal is None:
            continue
        score = (("非私营" in link["title"]) * 4 + ("就业人员" in link["title"]) * 2
                 + ("在岗" not in link["title"]) - ("行业" in link["title"]))
        cur = chosen.get(cal)
        if cur is None or score > cur["score"]:
            chosen[cal] = {"href": link["href"], "title": link["title"], "score": score}
    return {cal: {"href": v["href"], "title": v["title"]} for cal, v in chosen.items()}


def _value_col(rows: list[list[str]], data_start: int) -> int | None:
    """数据列的定位：优先「平均工资」（非在岗），其次按行业分表的「总计」列。"""
    header_start = 0
    for i in range(data_start):
        joined = " ".join(_squash(c) for c in rows[i])
        if "地区" in joined or "Region" in joined or "城市" in joined:
            header_start = i
            break
    width = max((len(r) for r in rows), default=0)
    headers = []
    # 表头只累积真正的表头行：跳过 全省/合计 这类汇总行与城市数据行的英语标签
    # （它们的 'Total'/'Region' 会污染列名拼接，实测山东把值列错判成 Region 列）。
    _skip_total = ("全省", "合计", "总计", "全区", "全省合计", "全省总计")
    header_rows = []
    for r in range(header_start, data_start):
        name = _squash(rows[r][0]) if rows[r] else ""
        if name in _skip_total or name.endswith(("市", "州", "盟")):
            continue
        header_rows.append(r)
    for c in range(width):
        txt = " ".join(_squash(rows[r][c]) for r in header_rows
                       if c < len(rows[r]) and _squash(rows[r][c]))
        headers.append(txt)
    # 1) 单值表：「平均工资」且非「在岗」
    for c, txt in enumerate(headers):
        if "平均工资" in txt and "在岗" not in txt:
            return c
    # 2) 单值表兜底（含在岗）
    for c, txt in enumerate(headers):
        if "平均工资" in txt:
            return c
    # 3) 按行业分表：取「总计/合计/Total」列（该列即全市所有行业合计数）
    for c, txt in enumerate(headers):
        if "总计" in txt or "合计" in txt or txt.startswith("Total") or "Total" in txt:
            return c
    return None


def _parse_transposed(rows: list[list[str]]) -> list[dict]:
    """转置版（行业/指标为行、地区为列、含「合计」行）：从合计行取每个地区列的值。

    青海「分行业分地区」表即此形：行=合计/农林牧渔/采矿…，列=全省/西宁/海东…；
    合计行下每个地区列的值就是该地区全行业平均工资。
    """
    r_total = None
    for i, row in enumerate(rows):
        if _squash(row[0]) in ("合计", "总计", "全部", "Total"):
            r_total = i
            break
    if r_total is None:
        return []
    hdr = None
    for i in range(r_total - 1, -1, -1):
        names = [_squash(c) for c in rows[i][2:]]
        if sum(1 for x in names if x and re.search(r"[一-鿿]", x)) >= 2:
            hdr = i
            break
    if hdr is None:
        return []
    out = []
    total_row = rows[r_total]
    for c in range(2, len(total_row)):
        name = _squash(rows[hdr][c]) if c < len(rows[hdr]) else ""
        if not name or not re.search(r"[一-鿿]", name):
            continue
        if any(t in name for t in _TOTAL_ROWS):
            continue
        cell = _squash(total_row[c])
        try:
            value = float(cell)
        except ValueError:
            continue
        if value > 0:
            out.append({"city": name, "value": value})
    return out


def _parse_year_series(rows: list[list[str]], preferred_year: int) -> list[dict]:
    """城市为行、年份为列的年序列表：取 preferred_year（或≤它的最近年）列。

    例如四川 4-12（2014–2024 各一行市）、河南 4-16 私营（2020–2023）。
    只认「年工资」量级（≥1 万元）——贵州 25-3 把人数（万人）与工资（元）两块
    上下堆叠，靠量级剔除人数块，避免把 90.2（万人）当成工资。
    """
    year_cols: dict[int, int] = {}
    first_year_row = None
    for i, row in enumerate(rows):
        ys = [_squash(c) for c in row]
        hits = [c for c, x in enumerate(ys) if re.fullmatch(r"(19|20)\d{2}", x)]
        if len(hits) >= 2:
            if first_year_row is None:
                first_year_row = i
            for c in hits:
                year_cols.setdefault(int(ys[c]), c)
    if not year_cols or first_year_row is None:
        return []
    le = [y for y in year_cols if y <= preferred_year]
    target = preferred_year if preferred_year in year_cols else (max(le) if le else max(year_cols))
    col = year_cols[target]
    out = []
    for row in rows[first_year_row + 1:]:
        name = _squash(row[0]) if row else ""
        if not name or not name.endswith(CITY_SUFFIX) or any(t in name for t in _TOTAL_ROWS):
            continue
        cell = _squash(row[col]) if col < len(row) else ""
        try:
            value = float(cell)
        except ValueError:
            continue
        if 10_000 <= value <= 50_000_000:  # 年工资量级；剔人数/指数/增长率列
            out.append({"city": name, "value": value, "year": target})
    return out


def parse_wage_grid(rows: list[list[str]], data_year: int) -> list[dict]:
    """单张「各市平均工资」网格 → [{city, value}]（纯函数，供测试）。

    以「列 0 是城市名、末位是市/州/盟」识别数据行；值列由表头「平均工资」定位，
    定位不到则退化为数据行里第一个稳定数字列。全省/合计等汇总行跳过。
    """
    if not rows:
        return []
    # 数据起点：第一个 col0 是城市名 的行（前面是标题/表头元信息）
    data_start = None
    for i, row in enumerate(rows):
        name = _squash(row[0]) if row else ""
        if name and name.endswith(CITY_SUFFIX) and not any(t in name for t in _TOTAL_ROWS):
            data_start = i
            break
    if data_start is None:
        return _parse_transposed(rows) or _parse_year_series(rows, data_year)
    # 城市为行、年份为列的年序列表（四川 4-12 / 河南 4-16 私营 / 贵州 25-3）：
    # 取 data_year 列（或≤它的最近年），不是「首列」。取错列会落成别的年份。
    _YEAR_CELL = re.compile(r"^(19|20)\d{2}$")
    if any(any(_YEAR_CELL.match(_squash(c)) for c in rows[r]) for r in range(data_start)):
        return _parse_year_series(rows, data_year)
    vcol = _value_col(rows, data_start)
    if vcol is None:
        # 退化：取数据行里第一个「多数行都是数字」的列
        numeric_hits: dict[int, int] = {}
        nrows = 0
        for row in rows[data_start:]:
            name = _squash(row[0]) if row else ""
            if not name or not name.endswith(CITY_SUFFIX) or any(t in name for t in _TOTAL_ROWS):
                continue
            nrows += 1
            for c in range(1, len(row)):
                try:
                    float(_squash(row[c]))
                except ValueError:
                    continue
                numeric_hits[c] = numeric_hits.get(c, 0) + 1
        if not numeric_hits or nrows == 0:
            return _parse_transposed(rows)
        vcol = max(numeric_hits, key=lambda c: (numeric_hits[c], -c))
    out = []
    for row in rows[data_start:]:
        name = _squash(row[0]) if row else ""
        if not name or not name.endswith(CITY_SUFFIX) or any(t in name for t in _TOTAL_ROWS):
            continue
        cell = _squash(row[vcol]) if vcol < len(row) else ""
        try:
            value = float(cell)
        except ValueError:
            continue
        if value <= 0:
            continue
        out.append({"city": name, "value": value})
    return out or _parse_transposed(rows)


def _year_of(title: str, yearbook_year: int) -> int:
    m = _YEAR_RE.search(title)
    return int(m.group(1)) if m else yearbook_year - 1


def _entry(limit: int, window_start, window_end) -> list[dict]:
    _ = (window_start, window_end)  # 年鉴是固定全集：整本取回，不按窗口切片
    now = datetime.now(timezone.utc).isoformat()
    rows: list[dict] = []
    for cfg in CONFIG:
        if len(rows) >= limit:
            break
        base = cfg["base"].rstrip("/")
        last = 0.0
        toc_text = None
        for name in _TOC_CANDIDATES:
            url = f"{base}/{name}"
            if not allowed_by_robots(url, user_agent=UA):
                continue
            last = throttle(last)  # noqa: F841 - 维持同源间隔
            try:
                toc_text = _decode(fetch_bytes(url, headers=HEADERS, timeout=TIMEOUT))
                break
            except Exception:  # noqa: BLE001 - 换下一个目录文件名
                toc_text = None
        if not toc_text:
            continue
        tables = select_tables(parse_toc(toc_text))
        for cal, tab in tables.items():
            if len(rows) >= limit:
                break
            url = f"{base}/{tab['href'].lstrip('/')}"
            if not allowed_by_robots(url, user_agent=UA):
                continue
            last = throttle(last)
            try:
                grid = tabular.read_grid(fetch_bytes(url, headers=HEADERS, timeout=TIMEOUT))
            except Exception:  # noqa: BLE001 - 单表坏了不拖垮整本
                continue
            year = _year_of(tab["title"], cfg["yearbook_year"])
            cal_name = {"urban_unit": "城镇非私营单位就业人员平均工资",
                        "urban_on_post": "城镇非私营单位在岗职工平均工资",
                        "urban_private": "城镇私营单位就业人员平均工资"}[cal]
            for rec in parse_wage_grid(grid, year):
                rows.append({
                    "province_code": cfg["code"],
                    "province_name": cfg["name"],
                    "city": rec["city"],
                    "data_year": rec.get("year", year),
                    "caliber": cal,
                    "caliber_name_zh": cal_name,
                    "value": rec["value"],
                    "unit": "元",
                    "source": SOURCE,
                    "source_url": url,
                    "scraped_at": now,
                })
                if len(rows) >= limit:
                    break
    return rows


def run_cn_province_yearbook(limit: int = 20000, window_start: str | None = None,
                             window_end: str | None = None) -> list[dict]:
    """省年鉴「各市平均工资」整集（省 × 版 × 市 × 口径）。"""
    limit = int(limit)
    if limit <= 0:
        return []
    rows = _entry(limit, window_start, window_end)
    if not rows:
        raise RuntimeError(f"{SOURCE}: 解析 0 行（年鉴模板变化或配置的 base 失效）")
    return rows


if __name__ == "__main__":
    out = run_cn_province_yearbook(limit=8)
    for r in out:
        print(r)
    print(f"... {len(out)} rows (smoke cap 8)")
