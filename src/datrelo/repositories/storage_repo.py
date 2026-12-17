"""远端存储配置仓库。"""

from __future__ import annotations

from ..db import row_to_dict, utcnow_iso
from .base import BaseRepo


class StorageConfigRepo(BaseRepo):
    """存储配置的增删改查。"""

    def list_all(self) -> list[dict]:
        with self.conn() as conn:
            rows = conn.execute(
                "SELECT * FROM storage_config ORDER BY name COLLATE NOCASE"
            ).fetchall()
        return [row_to_dict(row) for row in rows]

    def get(self, storage_id: int) -> dict | None:
        with self.conn() as conn:
            row = conn.execute(
                "SELECT * FROM storage_config WHERE id = ?", (storage_id,)
            ).fetchone()
        return row_to_dict(row)

    def create(
        self,
        *,
        name: str,
        backend_type: str,
        endpoint: str | None,
        region: str | None,
        bucket: str,
        access_key: str,
        secret_key_enc: str,
    ) -> int:
        now = utcnow_iso()
        with self.conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO storage_config
                    (name, backend_type, endpoint, region, bucket,
                     access_key, secret_key_enc, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (name, backend_type, endpoint, region, bucket, access_key, secret_key_enc, now, now),
            )
            return int(cur.lastrowid)

    def update(
        self,
        storage_id: int,
        *,
        name: str,
        endpoint: str | None,
        region: str | None,
        bucket: str,
        access_key: str,
        secret_key_enc: str,
    ) -> None:
        with self.conn() as conn:
            conn.execute(
                """
                UPDATE storage_config
                SET name = ?, endpoint = ?, region = ?, bucket = ?,
                    access_key = ?, secret_key_enc = ?, updated_at = ?
                WHERE id = ?
                """,
                (name, endpoint, region, bucket, access_key, secret_key_enc, utcnow_iso(), storage_id),
            )

    def delete(self, storage_id: int) -> None:
        with self.conn() as conn:
            conn.execute("DELETE FROM storage_config WHERE id = ?", (storage_id,))

    def count_references(self, storage_id: int) -> int:
        """统计引用该存储配置的任务数量。"""
        with self.conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM task WHERE storage_config_id = ?", (storage_id,)
            ).fetchone()
        return int(row["n"])
