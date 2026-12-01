"""课纲结构：只产出章节标题与概念词，不产出素材正文。

两种模式：受控 LLM（注入 callable，返回 JSON 字符串）与无 LLM 的目录兜底聚类。
LLM 输出按白名单键校验（title/concepts），任何素材文本都不从这里进入课程。
"""
from __future__ import annotations

import json
from typing import Callable, Iterable

Outline = list[dict]


def _section(title: str, concepts: Iterable[str]) -> dict:
    clean = [str(c).strip() for c in concepts if str(c).strip()]
    return {"title": str(title).strip(), "concepts": clean}


def from_llm(llm: Callable[[str], str], topic: str, max_sections: int = 4) -> Outline:
    prompt = (
        "把主题拆成课程章节。只输出 JSON 数组，元素形如 "
        '{"title": "...", "concepts": ["..."]}；不要输出任何素材正文、链接或解释。\n'
        f"主题：{topic}\n最多 {max_sections} 节。"
    )
    raw = llm(prompt)
    data = json.loads(raw)
    if not isinstance(data, list) or not data:
        raise ValueError("LLM outline must be a non-empty JSON array")
    out: Outline = []
    for i, entry in enumerate(data[:max_sections]):
        if not isinstance(entry, dict):
            raise ValueError(f"LLM outline[{i}] must be an object")
        extra = set(entry) - {"title", "concepts"}
        if extra:
            raise ValueError(f"LLM outline[{i}] has non-structural keys: {sorted(extra)}")
        title = entry.get("title")
        concepts = entry.get("concepts")
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"LLM outline[{i}].title must be a non-empty string")
        if not isinstance(concepts, list) or not all(isinstance(c, str) for c in concepts):
            raise ValueError(f"LLM outline[{i}].concepts must be a string array")
        out.append(_section(title, concepts or [title]))
    if not out:
        raise ValueError("LLM outline produced no sections")
    return out


def from_catalog(view, topic: str, max_sections: int = 4) -> Outline:
    """无 LLM 兜底：用目录行（标题/主题）聚类成章节，章节名取 subject。"""
    rows = view.search([topic], limit=60)
    if not rows:
        return [_section(topic, [topic])]
    buckets: dict[str, list[dict]] = {}
    for row in rows:
        # 章节名/概念词必须是 search() 实际索引的字段（标题/主题/描述/创作者）；
        # 用 education_source/source 当概念词永远匹配不到自身行 → 整门课变空（no_match）。
        key = str(row.get("subject") or row.get("title") or topic)
        buckets.setdefault(key, []).append(row)
    ranked = sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:max_sections]
    return [_section(subject, [topic, subject]) for subject, _ in ranked]


def build(outline: Outline | None, topic: str, view, llm: Callable[[str], str] | None) -> Outline:
    if outline:
        return [_section(s["title"], s.get("concepts") or [s["title"]]) for s in outline]
    if llm is not None:
        return from_llm(llm, topic)
    return from_catalog(view, topic)
