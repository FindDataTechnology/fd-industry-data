"""目录读取适配：只经既有 `edu_catalog.store` 的行入口，不复制取数逻辑。"""
from __future__ import annotations

from typing import Any


def _text(row: dict) -> str:
    parts = [row.get("title"), row.get("description"), row.get("subject"),
             row.get("creator") or row.get("creators") or row.get("authors")]
    return " ".join(str(p) for p in parts if p).casefold()


class CatalogView:
    """已发布目录的只读视图。

    `store` 只需实现 `rows()`（`edu_catalog.store.CatalogStore` 的契约）。
    没有 resource_id / 许可层 / 来源 URL 的行不是「已发布条目」，一律不可见——
    与 discovery-surface 的「缺溯源字段不入发布态」同口径。
    """

    def __init__(self, store: Any):
        self._store = store
        self._index: dict[str, dict] | None = None
        self._all: list[dict] | None = None

    def rows(self) -> list[dict]:
        return list(self._store.rows())

    def _published(self) -> dict[str, dict]:
        if self._index is None:
            index: dict[str, dict] = {}
            for row in self.rows():
                if not row.get("resource_id"):
                    continue
                if not row.get("source_url") or not (row.get("license_layer") or row.get("license")):
                    continue
                index.setdefault(str(row["resource_id"]), row)
            self._index = index
        return self._index

    def _all_rows(self) -> list[dict]:
        if self._all is None:
            self._all = [r for r in self.rows() if r.get("resource_id")]
        return self._all

    def published_ids(self) -> list[str]:
        return sorted(self._published())

    def get(self, item_id: str) -> dict | None:
        return self._published().get(str(item_id))

    def search(self, terms: list[str], limit: int = 5) -> list[dict]:
        """按概念词在标题/描述/主题/创作者上做 AND 匹配；不做语义检索。

        候选包含未过发布态的行——由 `license.gate` 逐条拦截并在报告里给出原因；
        最终入课仍要求 `get()`（已发布）命中。
        """
        words = [w.casefold() for w in terms if w]
        hits = []
        for row in self._all_rows():
            text = _text(row)
            if all(w in text for w in words):
                hits.append(row)
        hits.sort(key=lambda r: (r.get("scraped_at") or ""), reverse=True)
        return hits[:limit]
