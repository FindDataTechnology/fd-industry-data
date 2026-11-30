"""客户自有课程库接入：把客户提供的素材清单规范化成启材目录行。

不抓取、不取正文：客户必须逐条声明来源 URL 与许可；缺任一即拒绝并给出原因。
产物是可直接喂给 `edu_assembly.cli --store` 的 JSONL。
"""
from __future__ import annotations

import json
from pathlib import Path

REQUIRED = ("resource_id", "title", "source_url", "license", "license_layer", "commercial_ok", "scraped_at")
FULLTEXT_OK = {"cc0", "cc0_pd", "cc-by", "oa_cc_by", "public-domain", "pd"}


def normalize(entry: dict) -> tuple[dict | None, str | None]:
    """返回 (行, None) 或 (None, 原因)。"""
    # 纯空白也算缺：fail-closed（`.strip()` 后为空即拒绝），否则空白 resource_id/license_layer
    # 会被接受却永远无法发布，虚增 accepted 并污染目录（education-customer-corpus 要求缺任一即拒）。
    missing = [k for k in REQUIRED
               if entry.get(k) is None
               or (isinstance(entry.get(k), str) and not entry.get(k).strip())]
    if missing:
        return None, "missing_" + ",".join(missing)
    layer = str(entry["license_layer"]).strip().lower()
    if not isinstance(entry["commercial_ok"], bool):
        return None, "commercial_ok_not_bool"
    url = str(entry["source_url"]).strip()
    if not url.lower().startswith(("http://", "https://")):
        return None, "unsupported_url_scheme"
    body_state = str(entry.get("body_state") or "link_only").lower()
    if body_state == "fulltext" and layer not in FULLTEXT_OK:
        # 客户声称有全文但许可层不支持落正文：降为外链，不静默当全文。
        body_state = "link_only"
    row = {
        "resource_id": str(entry["resource_id"]).strip(),
        "title": str(entry["title"]).strip(),
        "creator": str(entry.get("creator") or "").strip() or None,
        "subject": str(entry.get("subject") or "").strip() or None,
        "license": str(entry["license"]).strip(),
        "license_layer": layer,
        "commercial_ok": entry["commercial_ok"],
        "body_state": body_state,
        "source_url": url,
        "source": str(entry.get("source") or "customer-corpus").strip(),
        "scraped_at": str(entry["scraped_at"]).strip(),
    }
    return row, None


def ingest(entries: list[dict]) -> tuple[list[dict], list[dict]]:
    rows, rejected = [], []
    seen = set()
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            rejected.append({"index": i, "reason": "not_an_object"})
            continue
        row, reason = normalize(entry)
        if reason:
            rejected.append({"index": i, "resource_id": entry.get("resource_id"), "reason": reason})
            continue
        if row["resource_id"] in seen:
            rejected.append({"index": i, "resource_id": row["resource_id"], "reason": "duplicate_resource_id"})
            continue
        seen.add(row["resource_id"])
        rows.append(row)
    return rows, rejected


def load(path: Path) -> list[dict]:
    text = Path(path).read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("["):
        data = json.loads(text)
        return data if isinstance(data, list) else []
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog="edu-onboard")
    ap.add_argument("--manifest", required=True, help="客户清单（JSON 数组或 JSONL）")
    ap.add_argument("--out", required=True, help="输出目录（写 catalog.jsonl + report.json）")
    args = ap.parse_args(argv)

    rows, rejected = ingest(load(Path(args.manifest)))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "catalog.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else ""),
        encoding="utf-8")
    (out / "report.json").write_text(json.dumps(
        {"accepted": len(rows), "rejected": len(rejected), "items": rejected},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"accepted": len(rows), "rejected": len(rejected)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
