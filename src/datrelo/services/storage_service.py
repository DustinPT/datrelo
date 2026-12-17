"""远端存储配置服务。"""

from __future__ import annotations

from ..context import AppContext
from ..storage import StorageBackend, StorageError, build_backend


def mask_secret(value: str | None) -> str:
    """对密钥进行脱敏展示。"""
    if not value:
        return ""
    if len(value) <= 4:
        return "*" * len(value)
    return value[:2] + "*" * (len(value) - 4) + value[-2:]


class StorageService:
    """存储配置的读写、脱敏与后端构建。"""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx

    def list_configs(self) -> list[dict]:
        return self.ctx.storages.list_all()

    def get_config(self, storage_id: int) -> dict | None:
        return self.ctx.storages.get(storage_id)

    def get_masked(self, storage_id: int) -> dict | None:
        """返回脱敏后的配置，供界面展示。"""
        config = self.ctx.storages.get(storage_id)
        if config is None:
            return None
        return self.mask(config)

    @staticmethod
    def mask(config: dict) -> dict:
        masked = dict(config)
        masked["access_key_masked"] = mask_secret(config.get("access_key"))
        masked["secret_key_masked"] = "********" if config.get("secret_key_enc") else ""
        masked.pop("secret_key_enc", None)
        return masked

    def create(self, values: dict) -> int:
        return self.ctx.storages.create(
            name=values["name"],
            backend_type="s3",
            endpoint=values.get("endpoint") or None,
            region=values.get("region") or None,
            bucket=values["bucket"],
            access_key=values["access_key"],
            secret_key_enc=self.ctx.cipher.encrypt(values["secret_key"]),
        )

    def update(self, storage_id: int, values: dict) -> None:
        existing = self.ctx.storages.get(storage_id)
        if existing is None:
            raise StorageError("存储配置不存在")
        secret_key = values.get("secret_key")
        if not secret_key:
            # 未填写新密钥时沿用已有密钥
            secret_key_enc = existing["secret_key_enc"]
        else:
            secret_key_enc = self.ctx.cipher.encrypt(secret_key)
        self.ctx.storages.update(
            storage_id,
            name=values["name"],
            endpoint=values.get("endpoint") or None,
            region=values.get("region") or None,
            bucket=values["bucket"],
            access_key=values["access_key"],
            secret_key_enc=secret_key_enc,
        )

    def delete(self, storage_id: int) -> None:
        if self.ctx.storages.count_references(storage_id) > 0:
            raise StorageError("该存储配置仍被任务引用，无法删除")
        self.ctx.storages.delete(storage_id)

    def build_backend(self, config: dict) -> StorageBackend:
        """根据已保存的配置构建后端实例。"""
        return build_backend(
            backend_type=config.get("backend_type", "s3"),
            endpoint=config.get("endpoint"),
            region=config.get("region"),
            bucket=config["bucket"],
            access_key=config["access_key"],
            secret_key=self.ctx.cipher.decrypt(config["secret_key_enc"]),
        )

    def build_backend_by_id(self, storage_id: int) -> StorageBackend:
        config = self.ctx.storages.get(storage_id)
        if config is None:
            raise StorageError("存储配置不存在")
        return self.build_backend(config)

    def test_values(self, values: dict) -> None:
        """使用表单值测试连接（无需先保存）。"""
        secret_key = values.get("secret_key")
        if not secret_key and values.get("storage_id"):
            existing = self.ctx.storages.get(int(values["storage_id"]))
            if existing:
                secret_key = self.ctx.cipher.decrypt(existing["secret_key_enc"])
        backend = build_backend(
            backend_type="s3",
            endpoint=values.get("endpoint") or None,
            region=values.get("region") or None,
            bucket=values["bucket"],
            access_key=values["access_key"],
            secret_key=secret_key or "",
        )
        backend.test_connection()

    def test_saved(self, storage_id: int) -> None:
        self.build_backend_by_id(storage_id).test_connection()
