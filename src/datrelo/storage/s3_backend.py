"""S3 兼容存储后端实现。"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError

from .base import StorageBackend, StorageObject


class StorageError(RuntimeError):
    """存储访问失败异常。"""


class S3Backend(StorageBackend):
    """基于 boto3 的 S3 兼容存储后端。

    支持自定义 Endpoint（MinIO 等），采用路径寻址以兼容本地部署的对象存储。
    """

    # 流式传输的分块大小（8MB）
    CHUNK_SIZE = 8 * 1024 * 1024

    def __init__(
        self,
        *,
        endpoint: str | None,
        region: str | None,
        bucket: str,
        access_key: str,
        secret_key: str,
    ) -> None:
        self.bucket = bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint or None,
            region_name=region or None,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=BotoConfig(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    def test_connection(self) -> None:
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"无法访问 Bucket {self.bucket}: {exc}") from exc

    def upload_file(self, local_path: Path, key: str) -> str:
        try:
            self._client.upload_file(
                str(local_path),
                self.bucket,
                key,
                Config=boto3.s3.transfer.TransferConfig(
                    multipart_threshold=self.CHUNK_SIZE,
                    multipart_chunksize=self.CHUNK_SIZE,
                ),
            )
            meta = self._client.head_object(Bucket=self.bucket, Key=key)
            return (meta.get("ETag") or "").strip('"')
        except (ClientError, BotoCoreError, OSError) as exc:
            raise StorageError(f"上传 {key} 失败: {exc}") from exc

    def download_file(self, key: str, local_path: Path) -> None:
        local_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._client.download_file(self.bucket, key, str(local_path))
        except (ClientError, BotoCoreError, OSError) as exc:
            raise StorageError(f"下载 {key} 失败: {exc}") from exc

    def delete_object(self, key: str) -> None:
        try:
            self._client.delete_object(Bucket=self.bucket, Key=key)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"删除 {key} 失败: {exc}") from exc

    def delete_prefix(self, prefix: str) -> int:
        count = 0
        batch: list[dict] = []
        seen_keys: set[str] = set()
        root_placeholder = _dir_placeholder_key(prefix)
        ignored_error_keys = {root_placeholder} if root_placeholder else set()
        if root_placeholder:
            batch.append({"Key": root_placeholder})
            seen_keys.add(root_placeholder)
        for obj in self.list_objects(prefix):
            if obj.key in seen_keys:
                continue
            batch.append({"Key": obj.key})
            seen_keys.add(obj.key)
            if len(batch) == 1000:
                count += self._delete_batch(batch, ignored_error_keys=ignored_error_keys)
                batch = []
        if batch:
            count += self._delete_batch(batch, ignored_error_keys=ignored_error_keys)
        return count

    def _delete_batch(
        self, batch: list[dict], *, ignored_error_keys: set[str] | None = None
    ) -> int:
        try:
            resp = self._client.delete_objects(
                Bucket=self.bucket, Delete={"Objects": batch, "Quiet": True}
            )
            ignored = ignored_error_keys or set()
            errors = [
                error
                for error in resp.get("Errors", [])
                if str(error.get("Key") or "") not in ignored
            ]
            if errors:
                raise StorageError(f"批量删除部分失败: {errors}")
            ignored_count = sum(
                1
                for error in resp.get("Errors", [])
                if str(error.get("Key") or "") in ignored
            )
            return len(batch) - ignored_count
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"批量删除失败: {exc}") from exc

    def list_objects(self, prefix: str) -> Iterator[StorageObject]:
        paginator = self._client.get_paginator("list_objects_v2")
        try:
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                for item in page.get("Contents", []):
                    yield StorageObject(
                        key=item["Key"],
                        size=item.get("Size", 0),
                        etag=(item.get("ETag") or "").strip('"'),
                        last_modified=item["LastModified"].isoformat()
                        if item.get("LastModified")
                        else "",
                    )
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"列举 {prefix} 失败: {exc}") from exc

    def object_exists(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in ("404", "NoSuchKey", "NotFound"):
                return False
            raise StorageError(f"检查 {key} 失败: {exc}") from exc
        except BotoCoreError as exc:
            raise StorageError(f"检查 {key} 失败: {exc}") from exc


def _dir_placeholder_key(prefix: str) -> str:
    """返回目录前缀对应的 ``dir/`` 占位对象 key。"""
    normalized = (prefix or "").rstrip("/")
    return f"{normalized}/" if normalized else ""
