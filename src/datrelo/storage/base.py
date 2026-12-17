"""远端存储抽象层。

一期仅实现 S3 兼容存储，但通过统一接口封装上传、下载、删除和列举操作，
为后续扩展 FTP、SFTP 等后端预留能力。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


@dataclass
class StorageObject:
    """远端对象描述。"""

    key: str
    size: int
    etag: str
    last_modified: str


class StorageBackend(ABC):
    """远端存储后端统一接口。"""

    @abstractmethod
    def test_connection(self) -> None:
        """测试存储连接（检测 Bucket 可访问性）。失败时抛出异常。"""

    @abstractmethod
    def upload_file(self, local_path: Path, key: str) -> str:
        """以流式方式上传本地文件，返回对象 ETag。"""

    @abstractmethod
    def download_file(self, key: str, local_path: Path) -> None:
        """以流式方式下载对象到本地路径。"""

    @abstractmethod
    def delete_object(self, key: str) -> None:
        """删除指定对象。"""

    @abstractmethod
    def delete_prefix(self, prefix: str) -> int:
        """删除指定前缀下的所有对象，返回删除数量。"""

    @abstractmethod
    def list_objects(self, prefix: str) -> Iterator[StorageObject]:
        """列出指定前缀下的对象。"""

    @abstractmethod
    def object_exists(self, key: str) -> bool:
        """判断对象是否存在。"""


def normalize_prefix(prefix: str) -> str:
    """规范化远端路径前缀，去除多余斜杠，保留无尾斜杠形式。"""
    cleaned = "/".join(part for part in prefix.strip().split("/") if part)
    return cleaned


def join_key(*parts: str) -> str:
    """拼接远端对象 key，自动处理斜杠。"""
    segments: list[str] = []
    for part in parts:
        if not part:
            continue
        segments.extend(seg for seg in part.strip().split("/") if seg)
    return "/".join(segments)
