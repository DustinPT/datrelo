"""应用运行配置。

集中管理数据目录、数据库路径、脚本运行环境、执行超时等运行参数，
所有路径均位于应用工作目录之下，便于备份与排障。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _default_data_dir() -> Path:
    """计算默认数据目录。

    优先使用环境变量 ``DATRELO_DATA_DIR``，否则使用当前工作目录下的 ``data``。
    """
    env_dir = os.environ.get("DATRELO_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return (Path.cwd() / "data").resolve()


def _env_positive_int(name: str, default: int) -> int:
    """读取正整数环境变量，非法值直接报错。"""
    raw = os.environ.get(name)
    if raw is None:
        return default
    value = int(raw)
    if value <= 0:
        raise ValueError(f"{name} 必须是正整数")
    return value


class Config:
    """应用配置对象。"""

    def __init__(self, data_dir: Path | str | None = None) -> None:
        self.data_dir = Path(data_dir).expanduser().resolve() if data_dir else _default_data_dir()
        self.db_path = self.data_dir / "datrelo.db"
        self.scripts_dir = self.data_dir / "scripts"
        self.tmp_dir = self.data_dir / "tmp"
        self.logs_dir = self.data_dir / "logs"
        self.secret_key_file = self.data_dir / "secret.key"
        # 用于 Flask session 的密钥
        self.session_secret = os.environ.get("DATRELO_SECRET_KEY", "datrelo-local-session-key")
        # 执行脚本所使用的 Python 解释器
        self.python_bin = os.environ.get("DATRELO_PYTHON_BIN", sys.executable)
        # Schema 查询超时（秒）与输出大小上限（字节）
        self.schema_timeout = int(os.environ.get("DATRELO_SCHEMA_TIMEOUT", "15"))
        self.schema_max_bytes = int(os.environ.get("DATRELO_SCHEMA_MAX_BYTES", str(1024 * 1024)))
        # 备份/恢复脚本执行超时（秒）
        self.script_timeout = int(os.environ.get("DATRELO_SCRIPT_TIMEOUT", "3600"))
        # 单次执行日志大小上限（字节），超出后截断
        self.log_max_bytes = int(os.environ.get("DATRELO_LOG_MAX_BYTES", str(5 * 1024 * 1024)))
        # 全局同时执行的备份/恢复任务数上限
        self.max_concurrent_runs = _env_positive_int("DATRELO_MAX_CONCURRENT_RUNS", 2)

    def ensure_dirs(self) -> None:
        """确保所有受控子目录存在。"""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.scripts_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
