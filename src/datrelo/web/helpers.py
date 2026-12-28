"""Web 层公共辅助函数。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from flask import Flask, current_app

from .. import __version__

if TYPE_CHECKING:
    from ..app import Services


def services() -> "Services":
    """获取当前应用的服务集合。"""
    return current_app.extensions["datrelo"]


def fmt_time(value: str | None) -> str:
    """将 ISO 时间格式化为本地可读时间。"""
    if not value:
        return "-"
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def fmt_size(num: int | None) -> str:
    """人类可读的字节大小。"""
    if num is None:
        return "-"
    size = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def fmt_duration(ms: int | None) -> str:
    """格式化执行耗时。"""
    if ms is None:
        return "-"
    if ms < 1000:
        return f"{ms} ms"
    seconds = ms / 1000
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes = int(seconds // 60)
    return f"{minutes} m {int(seconds % 60)} s"


_STATUS_META = {
    "queued": ("排队中", "queued"),
    "running": ("执行中", "running"),
    "success": ("成功", "success"),
    "failed": ("失败", "failed"),
}

# 列表页默认每页条数。
PAGE_SIZE = 50


def parse_page(raw: str | None) -> int:
    """解析页码参数，非法值回退到第 1 页。"""
    try:
        page = int(raw)
    except (TypeError, ValueError):
        return 1
    return max(1, page)


def paginate(total: int, page: int, page_size: int = PAGE_SIZE) -> tuple[int, int, int]:
    """根据总数与页码计算分页信息。

    返回 ``(校正后的页码, 总页数, 偏移量)``，页码会被限制在有效范围内。
    """
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, total_pages)
    return page, total_pages, (page - 1) * page_size


def status_label(status: str) -> str:
    return _STATUS_META.get(status, (status, "unknown"))[0]


def status_class(status: str) -> str:
    return _STATUS_META.get(status, (status, "unknown"))[1]


def register_template_helpers(app: Flask) -> None:
    """注册模板过滤器与全局函数。"""
    # 局部导入，避免与路由模块产生导入环
    from .routes.auth import current_username, is_authenticated

    app.jinja_env.filters["fmt_time"] = fmt_time
    app.jinja_env.filters["fmt_size"] = fmt_size
    app.jinja_env.filters["fmt_duration"] = fmt_duration
    app.jinja_env.filters["status_label"] = status_label
    app.jinja_env.filters["status_class"] = status_class
    app.jinja_env.globals["app_version"] = __version__
    app.jinja_env.globals["is_authenticated"] = is_authenticated
    app.jinja_env.globals["current_admin_username"] = current_username


def parse_params(form, group_schema: dict) -> dict:
    """从表单中解析指定参数组的取值。

    布尔类型的字段总是显式返回 True/False，避免未勾选时缺失。
    """
    properties = group_schema.get("properties", {})
    result: dict = {}
    for name, field in properties.items():
        key = f"param__{name}"
        if field.get("type") == "boolean":
            result[name] = form.get(key) is not None
        else:
            value = form.get(key)
            if value not in (None, ""):
                result[name] = value
    return result


def read_log_lines(log_path: str | None, limit: int = 500) -> list[str]:
    """读取执行日志的末尾若干行。"""
    if not log_path:
        return []
    path = Path(log_path)
    if not path.is_file():
        return []
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return content[-limit:]
