"""spiders/cn-province-consumption —— 国家统计局分省年度居民人均消费支出（年更）。

数据表面：NBS 新门户 JSON 接口（不是旧 easyquery，旧接口 403 UrlACL）
    POST https://data.stats.gov.cn/dg/website/publicrelease/web/external/stream/esData
- tree=分省年度（rootId c4d82af16c3d4f0cb4f09d4af7d5888e），分类「人民生活」
- cid=7dbebcca62794c4da2b9ef9813d14564（居民人均消费支出）
- 指标：城镇 6515d6841f0e4344951fff13d4e01b07 / 农村 a94b600236fe437aaee2872625e5c1d5
- 一次一个省；年份由上游返回（2016–2025），空值跳过，不插值

出口：NBS 对云/家宽出口做 CWAP-waf 挑战，因此 manifest 声明
egress_secret: fd-industry-egress-fx01（envFrom 注入 HTTPS_PROXY）；不写代理时
回落直连，行为与 cn-province-wage 一致。

入口：run_cn_province_consumption(limit=1000) -> list[dict]
标准库 urllib，无第三方依赖。
"""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timezone

SOURCE = "cn-province-consumption"
URL = "https://data.stats.gov.cn/dg/website/publicrelease/web/external/stream/esData"
ROOT_ID = "c4d82af16c3d4f0cb4f09d4af7d5888e"
CID = "7dbebcca62794c4da2b9ef9813d14564"
INDICATORS = {
    "6515d6841f0e4344951fff13d4e01b07": ("urban", "城镇居民人均消费支出"),
    "a94b600236fe437aaee2872625e5c1d5": ("rural", "农村居民人均消费支出"),
}
HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/plain, */*",
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://data.stats.gov.cn/dg/website/page.html",
    "Origin": "https://data.stats.gov.cn",
}
TIMEOUT = 60

PROVINCES = [
    ("北京市", "110000000000"), ("天津市", "120000000000"), ("河北省", "130000000000"),
    ("山西省", "140000000000"), ("内蒙古自治区", "150000000000"), ("辽宁省", "210000000000"),
    ("吉林省", "220000000000"), ("黑龙江省", "230000000000"), ("上海市", "310000000000"),
    ("江苏省", "320000000000"), ("浙江省", "330000000000"), ("安徽省", "340000000000"),
    ("福建省", "350000000000"), ("江西省", "360000000000"), ("山东省", "370000000000"),
    ("河南省", "410000000000"), ("湖北省", "420000000000"), ("湖南省", "430000000000"),
    ("广东省", "440000000000"), ("广西壮族自治区", "450000000000"), ("海南省", "460000000000"),
    ("重庆市", "500000000000"), ("四川省", "510000000000"), ("贵州省", "520000000000"),
    ("云南省", "530000000000"), ("西藏自治区", "540000000000"), ("陕西省", "610000000000"),
    ("甘肃省", "620000000000"), ("青海省", "630000000000"), ("宁夏回族自治区", "640000000000"),
    ("新疆维吾尔自治区", "650000000000"),
]


def _fetch_province(name: str, code: str) -> dict:
    body = {
        "cid": CID,
        "indicatorIds": list(INDICATORS),
        "daCatalogId": "",
        "das": [{"text": name, "value": code}],
        "showType": "1",
        "dts": "",
        "rootId": ROOT_ID,
    }
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers=HEADERS, method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 - fixed host
        doc = json.loads(resp.read().decode("utf-8", "replace"))
    if not doc.get("success", True) or "data" not in doc:
        raise RuntimeError(f"{SOURCE}: {name} 取数失败：{str(doc)[:160]}")
    return doc


def run_cn_province_consumption(limit: int = 1000, window_start: str | None = None,
                                window_end: str | None = None) -> list[dict]:
    """All province x year x caliber rows (values only; missing years skipped)."""
    limit = int(limit)
    if limit <= 0:
        return []
    # Annual data is tiny and the runner's first-crawl window is "recent", which
    # would select only the not-yet-published year. Full history is the right
    # answer for this source, so the injected window is intentionally ignored.
    _ = (window_start, window_end)
    now = datetime.now(timezone.utc).isoformat()
    rows: list[dict] = []
    for name, code in PROVINCES:
        doc = _fetch_province(name, code)
        for period in doc.get("data") or []:
            digits = "".join(ch for ch in str(period.get("name") or "") if ch.isdigit())
            if len(digits) != 4:
                continue
            year = int(digits)
            for v in period.get("values") or []:
                meta = INDICATORS.get(v.get("_id"))
                if not meta or v.get("value") in (None, ""):
                    continue
                rows.append({
                    "region_code": code,
                    "region_name": name,
                    "year": str(year),
                    "caliber": meta[0],
                    "caliber_name_zh": meta[1],
                    "value": float(v["value"]),
                    "unit": v.get("du_name") or "元",
                    "source": SOURCE,
                    "source_url": URL,
                    "scraped_at": now,
                })
                if len(rows) >= limit:
                    return rows
    if not rows:
        raise RuntimeError(f"{SOURCE}: 解析 0 行（上游结构变化或全部被窗口过滤）")
    return rows


if __name__ == "__main__":
    out = run_cn_province_consumption(limit=5)
    for r in out:
        print(r)
    print(f"... {len(out)} rows (smoke cap 5)")
