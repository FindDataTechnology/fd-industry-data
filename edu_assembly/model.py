"""产物恒等：课程 id 绑定输入与目录快照。"""
from __future__ import annotations

import hashlib
import json
from typing import Iterable


def normalize_input(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


def course_id(topic: str, item_ids: Iterable[str]) -> str:
    """同输入 + 同快照 ⇒ 同 id；快照里任一条目增删 ⇒ id 变化。"""
    payload = json.dumps(
        {"topic": normalize_input(topic), "items": sorted({str(i) for i in item_ids})},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return "course-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
