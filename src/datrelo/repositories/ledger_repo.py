"""目录同步台账仓库。"""

from __future__ import annotations

from ..db import row_to_dict, utcnow_iso
from .base import BaseRepo


class LedgerRepo(BaseRepo):
    """目录同步台账访问。"""

    def load_for_task(self, task_id: int) -> dict[str, dict]:
        """加载指定任务的全部台账记录，按相对路径索引。"""
        with self.conn() as conn:
            rows = conn.execute(
                "SELECT * FROM sync_ledger WHERE task_id = ?", (task_id,)
            ).fetchall()
        return {row["rel_path"]: row_to_dict(row) for row in rows}

    def upsert_many(self, task_id: int, entries: list[dict]) -> None:
        """批量写入/更新台账记录。"""
        if not entries:
            return
        now = utcnow_iso()
        rows = [
            (
                task_id,
                item["rel_path"],
                int(item["size"]),
                float(item["mtime"]),
                item.get("content_hash"),
                item["remote_key"],
                now,
            )
            for item in entries
        ]
        with self.conn() as conn:
            conn.executemany(
                """
                INSERT INTO sync_ledger
                    (task_id, rel_path, size, mtime, content_hash, remote_key, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id, rel_path) DO UPDATE SET
                    size = excluded.size,
                    mtime = excluded.mtime,
                    content_hash = excluded.content_hash,
                    remote_key = excluded.remote_key,
                    synced_at = excluded.synced_at
                """,
                rows,
            )

    def delete_many(self, task_id: int, rel_paths: list[str]) -> None:
        if not rel_paths:
            return
        with self.conn() as conn:
            conn.executemany(
                "DELETE FROM sync_ledger WHERE task_id = ? AND rel_path = ?",
                [(task_id, path) for path in rel_paths],
            )

    def clear(self, task_id: int) -> None:
        with self.conn() as conn:
            conn.execute("DELETE FROM sync_ledger WHERE task_id = ?", (task_id,))
