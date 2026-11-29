"""LTI 挂载范围：把课程缩到 deep linking 选中的章节。"""


def scope_course(course: dict, section_id: str | None) -> dict:
    """section_id 为空 = 整门课；给了但不存在 = 显式报错（不静默回落整门）。"""
    if not section_id:
        return course
    for section in course.get("outline") or []:
        if section.get("section_id") == section_id:
            return {**course, "outline": [section]}
    raise ValueError(f"unknown section_id: {section_id}")


def deep_link_items(course: dict, section_id: str | None = None) -> list[dict]:
    """deep linking 响应里的 content_items（一章或整门）。"""
    scoped = scope_course(course, section_id)
    title = scoped["title"] if not section_id else scoped["outline"][0]["title"]
    custom = {"section_id": section_id} if section_id else {}
    return [{
        "type": "ltiResourceLink",
        "title": title,
        "custom": custom,
    }]
