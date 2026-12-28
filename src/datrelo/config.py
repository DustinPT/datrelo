"""应用运行配置。

集中管理数据目录、数据库路径、脚本运行环境、执行超时等运行参数，
所有路径均位于应用工作目录之下，便于备份与排障。

管理员账号等需要显式管理的配置从数据目录下的 ``config.toml`` 读取，
启动阶段即完成校验，配置缺失或非法时直接报错退出（fail-fast）。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

try:  # Python 3.11+ 自带 tomllib，3.10 回退到 tomli
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - 仅在 Python 3.10 触发
    import tomli as tomllib  # type: ignore[no-redef]


class AppConfigError(RuntimeError):
    """应用配置文件（``config.toml``）缺失或非法。"""


@dataclass(frozen=True)
class AdminAccount:
    """单一管理员账号。"""

    username: str
    password_hash: str


@dataclass(frozen=True)
class AppFileConfig:
    """``config.toml`` 解析结果。"""

    admin: AdminAccount


def _validate_password_hash(value: object, *, path: Path) -> str:
    """校验密码哈希字段，返回去空白后的取值。"""
    if not isinstance(value, str) or not value.strip():
        raise AppConfigError(f"配置文件 {path} 中的 admin.password_hash 不能为空")
    password_hash = value.strip()
    # Werkzeug 生成的哈希统一为 ``method$salt$hash`` 三段式结构
    if password_hash.count("$") < 2:
        raise AppConfigError(
            f"配置文件 {path} 中的 admin.password_hash 格式无效，"
            "请使用 werkzeug.security.generate_password_hash 生成"
        )
    return password_hash


def load_app_config(path: Path) -> AppFileConfig:
    """读取并校验应用配置文件。

    要求存在 ``[admin]`` 段落，且 ``username`` 与 ``password_hash`` 均合法；
    文件缺失、TOML 解析失败或字段不完整时抛出 :class:`AppConfigError`。
    """
    if not path.is_file():
        raise AppConfigError(
            f"未找到应用配置文件 {path}，请在数据目录下创建 config.toml 并配置 [admin] 管理员账号"
        )
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise AppConfigError(f"配置文件 {path} 解析失败：{exc}") from exc
    except OSError as exc:
        raise AppConfigError(f"配置文件 {path} 读取失败：{exc}") from exc

    admin = data.get("admin")
    if not isinstance(admin, dict):
        raise AppConfigError(f"配置文件 {path} 缺少 [admin] 段落")
    username = admin.get("username")
    if not isinstance(username, str) or not username.strip():
        raise AppConfigError(f"配置文件 {path} 中的 admin.username 不能为空")
    password_hash = _validate_password_hash(admin.get("password_hash"), path=path)
    return AppFileConfig(admin=AdminAccount(username=username.strip(), password_hash=password_hash))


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
        # 应用配置文件（管理员账号等显式配置），随数据目录迁移
        self.app_config_path = self.data_dir / "config.toml"
        # 读取并校验管理员账号等文件配置，缺失或非法时启动即失败
        self.app_config = load_app_config(self.app_config_path)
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
