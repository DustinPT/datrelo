"""软件备份历史仓库。"""

from __future__ import annotations

from ..db import row_to_dict, utcnow_iso
from .base import BaseRepo


class BackupRepo(BaseRepo):
    """软件数据备份记录的存储访问。"""

    def create(
        self,
        *,
        task_id: int,
        run_id: int,
        script_version_id: int,
        schema_snapshot: str,
        backup_params_json: str,
        remote_prefix: str,
        file_count: int,
        total_size: int,
    ) -> int:
        with self.conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO software_backup
                    (task_id, run_id, script_version_id, schema_snapshot,
                     backup_params_json, remote_prefix, file_count, total_size, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    run_id,
                    script_version_id,
                    schema_snapshot,
                    backup_params_json,
                    remote_prefix,
                    file_count,
                    total_size,
                    utcnow_iso(),
                ),
            )
            return int(cur.lastrowid)

    def get(self, backup_id: int) -> dict | None:
        with self.conn() as conn:
            row = conn.execute(
                "SELECT * FROM software_backup WHERE id = ?", (backup_id,)
            ).fetchone()
        return row_to_dict(row)

    def list_by_task(self, task_id: int) -> list[dict]:
        with self.conn() as conn:
            rows = conn.execute(
                "SELECT * FROM software_backup WHERE task_id = ? ORDER BY created_at DESC, id DESC",
                (task_id,),
            ).fetchall()
        return [row_to_dict(row) for row in rows]

    def list_all(self, limit: int = 200) -> list[dict]:
        with self.conn() as conn:
            rows = conn.execute(
                """
                SELECT b.*, t.name AS task_name
                FROM software_backup b
                LEFT JOIN task t ON t.id = b.task_id
                ORDER BY b.created_at DESC, b.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [row_to_dict(row) for row in rows]

    def list_oldest_success(self, task_id: int, exclude_id: int) -> list[dict]:
        """按时间升序返回成功备份，用于保留数量清理。"""
        with self.conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM software_backup
                WHERE task_id = ? AND id != ?
                ORDER BY created_at ASC, id ASC
                """,
                (task_id, exclude_id),
            ).fetchall()
        return [row_to_dict(row) for row in rows]

    def delete(self, backup_id: int) -> None:
        with self.conn() as conn:
            conn.execute("DELETE FROM software_backup WHERE id = ?", (backup_id,))
