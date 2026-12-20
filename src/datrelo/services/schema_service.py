"""Schema 查询、校验与表单元数据生成。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

# 一期支持的参数字段类型
SUPPORTED_TYPES = {"string", "integer", "number", "boolean"}
# 一期支持的字段关键字
SUPPORTED_KEYWORDS = {
    "type",
    "title",
    "description",
    "default",
    "enum",
    "minimum",
    "maximum",
    "minLength",
    "maxLength",
    "pattern",
}
# 对象层允许的关键字
OBJECT_KEYWORDS = {"type", "title", "description", "properties", "required", "additionalProperties"}
REQUIRED_GROUPS = ("backup",)
OPTIONAL_GROUPS = ("restore",)
GROUPS = REQUIRED_GROUPS + OPTIONAL_GROUPS


class SchemaError(ValueError):
    """Schema 非法或无法获取。"""


def fetch_schema(
    python_bin: str, script_path: Path, *, timeout: int, max_bytes: int
) -> dict:
    """执行 ``python <script> --schema`` 并解析 JSON 输出。"""
    script_path = Path(script_path).resolve()
    try:
        proc = subprocess.run(
            [python_bin, str(script_path), "--schema"],
            capture_output=True,
            timeout=timeout,
            cwd=str(script_path.parent),
        )
    except subprocess.TimeoutExpired as exc:
        raise SchemaError(f"Schema 查询超时（超过 {timeout} 秒）") from exc
    except OSError as exc:
        raise SchemaError(f"无法启动脚本: {exc}") from exc

    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        raise SchemaError(f"Schema 查询失败（退出码 {proc.returncode}）: {stderr[:500]}")

    raw = proc.stdout
    if len(raw) > max_bytes:
        raise SchemaError(f"Schema 输出过大（超过 {max_bytes} 字节）")

    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        raise SchemaError("Schema 查询未输出任何内容")
    try:
        schema = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SchemaError(f"Schema 输出不是合法 JSON: {exc}") from exc
    if not isinstance(schema, dict):
        raise SchemaError("Schema 根节点必须是对象")
    return schema


def validate_schema(schema: dict) -> None:
    """校验 Schema 是否符合一期协议。"""
    if schema.get("type") not in (None, "object"):
        raise SchemaError("Schema 根节点 type 必须为 object")

    props = _get_root_properties(schema)

    for group in REQUIRED_GROUPS:
        if group not in props:
            raise SchemaError(f"Schema 必须定义 {group} 参数组")
        _validate_group(group, props[group])

    for group in OPTIONAL_GROUPS:
        if group in props:
            _validate_group(group, props[group])


def has_group(schema: dict, group: str) -> bool:
    """判断 Schema 是否声明了指定参数组。"""
    props = _get_root_properties(schema)
    return group in props


def get_group_schema(schema: dict, group: str, *, required: bool = False) -> dict | None:
    """安全读取指定参数组的 Schema。"""
    props = _get_root_properties(schema)
    group_schema = props.get(group)
    if group_schema is None and required:
        raise SchemaError(f"Schema 缺少 {group} 参数组")
    return group_schema


def supports_restore(schema: dict) -> bool:
    """判断脚本是否声明了恢复能力。"""
    return has_group(schema, "restore")


def _get_root_properties(schema: dict) -> dict:
    props = schema.get("properties")
    if not isinstance(props, dict):
        raise SchemaError("Schema 根节点必须包含 properties")
    return props


def _validate_group(group: str, group_schema) -> None:
    if not isinstance(group_schema, dict):
        raise SchemaError(f"{group} 参数组必须是对象")
    if group_schema.get("type") != "object":
        raise SchemaError(f"{group} 参数组 type 必须为 object")

    unsupported = set(group_schema.keys()) - OBJECT_KEYWORDS
    if unsupported:
        raise SchemaError(
            f"{group} 参数组包含不支持的字段: {', '.join(sorted(unsupported))}"
        )

    properties = group_schema.get("properties", {})
    if not isinstance(properties, dict):
        raise SchemaError(f"{group}.properties 必须是对象")

    required = group_schema.get("required", [])
    if not isinstance(required, list) or any(not isinstance(x, str) for x in required):
        raise SchemaError(f"{group}.required 必须是字符串数组")
    for name in required:
        if name not in properties:
            raise SchemaError(f"{group}.required 引用了未定义的参数: {name}")

    for name, field in properties.items():
        _validate_field(group, name, field)


def _validate_field(group: str, name: str, field) -> None:
    if not isinstance(field, dict):
        raise SchemaError(f"{group}.{name} 必须是对象")

    field_type = field.get("type")
    if field_type not in SUPPORTED_TYPES:
        raise SchemaError(
            f"{group}.{name} 的类型 {field_type!r} 不受支持"
            f"（一期仅支持 {', '.join(sorted(SUPPORTED_TYPES))}）"
        )

    unsupported = set(field.keys()) - SUPPORTED_KEYWORDS
    if unsupported:
        raise SchemaError(
            f"{group}.{name} 包含不支持的字段: {', '.join(sorted(unsupported))}"
        )

    if not field.get("title"):
        raise SchemaError(f"{group}.{name} 缺少 title")

    enum = field.get("enum")
    if enum is not None:
        if not isinstance(enum, list) or not enum:
            raise SchemaError(f"{group}.{name}.enum 必须是非空数组")
        if field_type not in ("string", "integer", "number"):
            raise SchemaError(f"{group}.{name} 的 enum 仅支持字符串或数字类型")

    for bound in ("minimum", "maximum"):
        if bound in field and not isinstance(field[bound], (int, float)):
            raise SchemaError(f"{group}.{name}.{bound} 必须是数字")
    for bound in ("minLength", "maxLength"):
        if bound in field and not isinstance(field[bound], int):
            raise SchemaError(f"{group}.{name}.{bound} 必须是整数")
    if "pattern" in field and not isinstance(field["pattern"], str):
        raise SchemaError(f"{group}.{name}.pattern 必须是字符串")


def build_form_fields(group_schema: dict) -> list[dict]:
    """根据参数组 Schema 生成前端表单字段描述列表。"""
    properties = group_schema.get("properties", {})
    required = set(group_schema.get("required", []))
    fields: list[dict] = []
    for name, field in properties.items():
        fields.append(
            {
                "name": name,
                "type": field.get("type", "string"),
                "title": field.get("title", name),
                "description": field.get("description", ""),
                "default": field.get("default"),
                "enum": field.get("enum"),
                "required": name in required,
                "minimum": field.get("minimum"),
                "maximum": field.get("maximum"),
                "minLength": field.get("minLength"),
                "maxLength": field.get("maxLength"),
                "pattern": field.get("pattern"),
            }
        )
    return fields


def validate_params(group_schema: dict, params: dict) -> dict:
    """按参数组 Schema 校验用户提交的参数，返回规范化后的参数。"""
    properties = group_schema.get("properties", {})
    required = group_schema.get("required", [])
    result: dict = {}

    for name, field in properties.items():
        raw = params.get(name, None)
        if raw is None or raw == "":
            if name in required:
                raise SchemaError(f"参数「{field.get('title', name)}」为必填项")
            if "default" in field:
                result[name] = field["default"]
            continue
        result[name] = _coerce(field, raw, name)

    return result


def _coerce(field: dict, raw, name: str):
    field_type = field.get("type")
    title = field.get("title", name)

    if field_type == "boolean":
        if isinstance(raw, bool):
            value = raw
        elif isinstance(raw, str):
            value = raw.strip().lower() in ("1", "true", "yes", "on", "是")
        else:
            value = bool(raw)
        return value

    if field_type in ("integer", "number"):
        try:
            value = int(raw) if field_type == "integer" else float(raw)
        except (TypeError, ValueError) as exc:
            raise SchemaError(f"参数「{title}」必须是{'整数' if field_type == 'integer' else '数字'}") from exc
        if "minimum" in field and value < field["minimum"]:
            raise SchemaError(f"参数「{title}」不能小于 {field['minimum']}")
        if "maximum" in field and value > field["maximum"]:
            raise SchemaError(f"参数「{title}」不能大于 {field['maximum']}")
        if field.get("enum") and value not in field["enum"]:
            raise SchemaError(f"参数「{title}」取值不在允许范围内")
        return value

    # string
    value = str(raw)
    if "minLength" in field and len(value) < field["minLength"]:
        raise SchemaError(f"参数「{title}」长度不能小于 {field['minLength']}")
    if "maxLength" in field and len(value) > field["maxLength"]:
        raise SchemaError(f"参数「{title}」长度不能大于 {field['maxLength']}")
    if field.get("enum") and value not in field["enum"]:
        raise SchemaError(f"参数「{title}」取值不在允许范围内")
    if field.get("pattern"):
        import re

        if not re.fullmatch(field["pattern"], value):
            raise SchemaError(f"参数「{title}」格式不符合要求")
    return value
