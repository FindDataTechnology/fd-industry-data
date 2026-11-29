"""许可感知的课程组装（education-course-assembly）。

输入主题/大纲 → 从启材目录取料 → 课程产物 + 课程级许可清单 → 标准出口。

本包与目录解耦：只经 `edu_catalog.store.CatalogStore` 的行数据与许可字段取料，
不复制采集/检索实现。运行时零外部依赖（见 schema.py：自带最小校验器）。
"""
from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.1.0"
