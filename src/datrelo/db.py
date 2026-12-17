"""SQLite 访问层。

提供连接管理、初始化建表和常用的行转换工具。应用为本地单用户场景，
采用短连接 + 行工厂的方式保持实现简单。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def utcnow_iso() -> str:
    """返回当前 UTC 时间的 ISO 字符串（秒精度）。"""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(db_path: Path) -> sqlite3.Connection:
    """创建数据库连接并启用外键约束。"""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path) -> None:
    """初始化数据库结构（幂等）。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    sql = SCHEMA_FILE.read_text(encoding="utf-8")
    conn = connect(db_path)
    try:
        conn.executescript(sql)
        conn.commit()
    finally:
        conn.close()


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    """将 sqlite3.Row 转换为普通字典。"""
    if row is None:
        return None
    return {key: row[key] for key in row.keys()}
