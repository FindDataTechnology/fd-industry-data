"""课程产物 / 许可清单的最小 JSON Schema 校验器（零外部依赖）。

支持的子集：type(object/array/string/boolean/number/integer)、required、
properties、items、enum。文件里出现的其它键（$schema/$id/title）忽略。
运行时不必为几行校验引入 jsonschema；schema 文件本身仍是可对外消费的契约。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCHEMA_DIR = Path(__file__).resolve().parent / "schemas"
_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "number": (int, float),
    "integer": int,
}


class SchemaError(ValueError):
    """产物不符合声明的 schema。"""


def load_schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))


def _check(value: Any, schema: dict, path: str) -> None:
    expected = schema.get("type")
    if expected:
        py = _TYPES[expected]
        # bool 是 int 的子类：integer 不接受 True/False，避免「计数=真」这种误过。
        ok = isinstance(value, py) and not (expected in ("integer", "number") and isinstance(value, bool))
        if not ok:
            raise SchemaError(f"{path or '$'}: 期望 {expected}，实际 {type(value).__name__}")
    if "enum" in schema and value not in schema["enum"]:
        raise SchemaError(f"{path or '$'}: {value!r} 不在 {schema['enum']} 中")
    if isinstance(value, dict):
        for key in schema.get("required") or []:
            if key not in value:
                raise SchemaError(f"{path or '$'}: 缺必填字段 {key}")
        for key, sub in (schema.get("properties") or {}).items():
            if key in value:
                _check(value[key], sub, f"{path}.{key}" if path else key)
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            _check(item, schema["items"], f"{path}[{i}]")


def validate(doc: Any, schema: dict) -> None:
    """不通过即抛 SchemaError；通过返回 None。"""
    _check(doc, schema, "")


def validate_course(doc: Any) -> None:
    validate(doc, load_schema("course.schema.json"))


def validate_license_manifest(doc: Any) -> None:
    validate(doc, load_schema("license-manifest.schema.json"))
