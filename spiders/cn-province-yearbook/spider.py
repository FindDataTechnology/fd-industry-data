"""spiders/cn-province-yearbook —— 省级统计年鉴「各市平均工资」抓取（年更）。

背景：国家统计局《中国城市统计年鉴》2019 年后取消就业工资指标，城市级平均
工资只剩各省自己的《统计年鉴》。多数省的电子版年鉴用同一套「网页书」模板
（中国统计出版社产）：

    <base>/indexch.htm          frameset
    <base>/lefte.htm (或 left.htm)   目录：<a href='html/NNNN.xls'>4-13 各市城镇非私营单位就业人员平均工资(2024年)</a>
    <base>/html/NNNN.xls        单张表（BIFF .xls）

所以「加一个省」= 在 CONFIG 里加一行 base URL，不写专用解析器。目录正则与
表格解析是通用的：只要该省那本年鉴里有一张「各市/分市/设区市 … 平均工资」
的整体表（非按行业/分组），就能抽出「每市一条数值」。

只取「整市一个值」的表：按行业分、按登记注册类型分组、和指数（一个市多行）
的表一律跳过——多行表无法无歧义地折成一个数，宁缺不猜（与 city_wage_read 同口径）。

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
UA = "Mozilla/5.0 (compatible; FindDataIndustryBot/1.0)"

#: 省 → 年鉴「网页书」base（含 indexch.htm / lefte.htm / html/*.xls 的目录）。
#: 一行一个版本；加省就是加一行。已实证：河南 2023–2025 三版均有 4-13/4-16
#: 整市平均工资表（18 市 × 非私营/私营两口径）。
CONFIG = [
    {"code": "ha", "name": "河南", "yearbook_year": 2025,
     "base": "https://oss.henan.gov.cn/sbgt-wztipt/attachment/hntjj/hntj/lib/tjnj/2025/zk"},
    {"code": "ha", "name": "河南", "yearbook_year": 2024,
     "base": "https://oss.henan.gov.cn/sbgt-wztipt/attachment/hntjj/hntj/lib/tjnj/2024nj/zk"},
    {"code": "ha", "name": "河南", "yearbook_year": 2023,
     "base": "https://oss.henan.gov.cn/sbgt-wztipt/attachment/hntjj/hntj/lib/tjnj/2023nj/zk"},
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
    """整市平均工资表 → 口径；不是「整市一个值」的表返回 None。"""
    if any(bad in title for bad in ("行业", "分组", "规模以上", "登记注册", "指数", "控股", "经济类型")):
        return None
    if not any(m in title for m in ("各市", "分市", "设区市", "各设区市", "州市", "市（州）", "市(州)", "各市州", "市区")):
        return None
    if "私营" in title and "非私营" not in title:
        return "urban_private"
    if "在岗" in title:
        return "urban_on_post"
    return "urban_unit"


def select_tables(links: list[dict]) -> dict[str, dict]:
    """按口径选表：每个口径取一张，非私营/就业人员优先（纯函数）。"""
    chosen: dict[str, dict] = {}
    for link in links:
        cal = _caliber(link["title"])
        if cal is None:
            continue
        score = ("非私营" in link["title"]) * 4 + ("就业人员" in link["title"]) * 2 + ("在岗" not in link["title"])
        cur = chosen.get(cal)
        if cur is None or score > cur["score"]:
            chosen[cal] = {"href": link["href"], "title": link["title"], "score": score}
    return {cal: {"href": v["href"], "title": v["title"]} for cal, v in chosen.items()}


def _avg_col(rows: list[list[str]], data_start: int) -> int | None:
    """在数据行之前的表头里找「平均工资」列；偏好非在岗的那一列。

    只从「地区/Region/城市」表头行起拼接，避免把表名（也含「平均工资」）当成列头。
    """
    header_start = 0
    for i in range(data_start):
        joined = " ".join(_squash(c) for c in rows[i])
        if "地区" in joined or "Region" in joined or "城市" in joined:
            header_start = i
            break
    width = max((len(r) for r in rows), default=0)
    headers = []
    for c in range(width):
        txt = " ".join(_squash(rows[r][c]) for r in range(header_start, data_start)
                       if c < len(rows[r]) and _squash(rows[r][c]))
        headers.append(txt)
    # 1) 含「平均工资」且不含「在岗」
    for c, txt in enumerate(headers):
        if "平均工资" in txt and "在岗" not in txt:
            return c
    # 2) 含「平均工资」（含在岗兜底）
    for c, txt in enumerate(headers):
        if "平均工资" in txt:
            return c
    return None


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
        return []
    vcol = _avg_col(rows, data_start)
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
            return []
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
    return out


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
                toc_text = _decode(fetch_bytes(url, headers={"User-Agent": UA}, timeout=TIMEOUT))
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
                grid = tabular.read_grid(fetch_bytes(url, headers={"User-Agent": UA}, timeout=TIMEOUT))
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
                    "data_year": year,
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
