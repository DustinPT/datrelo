"""数据访问层基类。"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import sqlite3

from ..db import connect


class BaseRepo:
    """提供连接上下文管理的基础仓库。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        """打开一个自动提交/回滚的数据库连接。"""
        connection = connect(self.db_path)
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
