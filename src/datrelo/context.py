"""应用上下文。

集中持有配置、凭据加解密器和各仓库实例，便于在 Web 请求与后台线程
之间共享一致的数据访问入口。
"""

from __future__ import annotations

from .config import Config
from .crypto import CredentialCipher
from .repositories import (
    BackupRepo,
    LedgerRepo,
    RunRepo,
    ScriptRepo,
    StorageConfigRepo,
    TaskRepo,
)


class AppContext:
    """应用运行时上下文。"""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.cipher = CredentialCipher(config.secret_key_file)
        self.storages = StorageConfigRepo(config.db_path)
        self.scripts = ScriptRepo(config.db_path)
        self.tasks = TaskRepo(config.db_path)
        self.runs = RunRepo(config.db_path)
        self.backups = BackupRepo(config.db_path)
        self.ledgers = LedgerRepo(config.db_path)
