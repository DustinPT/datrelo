"""存储后端工厂与统一导出。"""

from __future__ import annotations

from .base import StorageBackend, StorageObject, join_key, normalize_prefix
from .s3_backend import S3Backend, StorageError

__all__ = [
    "StorageBackend",
    "StorageObject",
    "StorageError",
    "S3Backend",
    "build_backend",
    "join_key",
    "normalize_prefix",
]


def build_backend(
    *,
    backend_type: str,
    endpoint: str | None,
    region: str | None,
    bucket: str,
    access_key: str,
    secret_key: str,
) -> StorageBackend:
    """根据配置构建存储后端实例。"""
    if backend_type == "s3":
        return S3Backend(
            endpoint=endpoint,
            region=region,
            bucket=bucket,
            access_key=access_key,
            secret_key=secret_key,
        )
    raise StorageError(f"不支持的存储类型: {backend_type}")
