"""备份任务仓库。

任务公共信息存于 ``task`` 表，类型专属配置分别存于
``directory_task_config`` 与 ``software_task_config`` 表。
"""

from __future__ import annotations

from ..db import row_to_dict, utcnow_iso
from .base import BaseRepo

_TASK_SELECT = """
SELECT t.*,
       d.source_dir        AS source_dir,
       d.use_gitignore     AS use_gitignore,
       d.include_patterns  AS include_patterns,
       d.exclude_patterns  AS exclude_patterns,
       s.script_version_id AS script_version_id,
       s.backup_params_json AS backup_params_json,
       s.retention_count   AS retention_count,
       st.name             AS storage_name
FROM task t
LEFT JOIN directory_task_config d ON d.task_id = t.id
LEFT JOIN software_task_config  s ON s.task_id = t.id
LEFT JOIN storage_config        st ON st.id = t.storage_config_id
"""


class TaskRepo(BaseRepo):
    """备份任务的增删改查。"""

    def list_tasks(self, task_type: str | None = None) -> list[dict]:
        sql = _TASK_SELECT
        params: tuple = ()
        if task_type:
            sql += " WHERE t.task_type = ?"
            params = (task_type,)
        sql += " ORDER BY t.created_at DESC"
        with self.conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [row_to_dict(row) for row in rows]

    def get_task(self, task_id: int) -> dict | None:
        with self.conn() as conn:
            row = conn.execute(_TASK_SELECT + " WHERE t.id = ?", (task_id,)).fetchone()
        return row_to_dict(row)

    def count_tasks(self) -> int:
        with self.conn() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM task").fetchone()
        return int(row["n"])

    def create_directory_task(
        self,
        *,
        name: str,
        enabled: bool,
        schedule_cron: str | None,
        storage_config_id: int,
        remote_path: str,
        source_dir: str,
        use_gitignore: bool,
        include_patterns: str,
        exclude_patterns: str,
    ) -> int:
        now = utcnow_iso()
        with self.conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO task
                    (name, task_type, enabled, schedule_cron, storage_config_id,
                     remote_path, created_at, updated_at)
                VALUES (?, 'directory', ?, ?, ?, ?, ?, ?)
                """,
                (name, int(enabled), schedule_cron, storage_config_id, remote_path, now, now),
            )
            task_id = int(cur.lastrowid)
            conn.execute(
                """
                INSERT INTO directory_task_config
                    (task_id, source_dir, use_gitignore, include_patterns, exclude_patterns)
                VALUES (?, ?, ?, ?, ?)
                """,
                (task_id, source_dir, int(use_gitignore), include_patterns, exclude_patterns),
            )
            return task_id

    def create_software_task(
        self,
        *,
        name: str,
        enabled: bool,
        schedule_cron: str | None,
        storage_config_id: int,
        remote_path: str,
        script_version_id: int,
        backup_params_json: str,
        retention_count: int,
    ) -> int:
        now = utcnow_iso()
        with self.conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO task
                    (name, task_type, enabled, schedule_cron, storage_config_id,
                     remote_path, created_at, updated_at)
                VALUES (?, 'software', ?, ?, ?, ?, ?, ?)
                """,
                (name, int(enabled), schedule_cron, storage_config_id, remote_path, now, now),
            )
            task_id = int(cur.lastrowid)
            conn.execute(
                """
                INSERT INTO software_task_config
                    (task_id, script_version_id, backup_params_json, retention_count)
                VALUES (?, ?, ?, ?)
                """,
                (task_id, script_version_id, backup_params_json, retention_count),
            )
            return task_id

    def update_common(
        self,
        task_id: int,
        *,
        name: str,
        enabled: bool,
        schedule_cron: str | None,
        storage_config_id: int,
        remote_path: str,
    ) -> None:
        with self.conn() as conn:
            conn.execute(
                """
                UPDATE task
                SET name = ?, enabled = ?, schedule_cron = ?, storage_config_id = ?,
                    remote_path = ?, updated_at = ?
                WHERE id = ?
                """,
                (name, int(enabled), schedule_cron, storage_config_id, remote_path, utcnow_iso(), task_id),
            )

    def update_directory_config(
        self,
        task_id: int,
        *,
        source_dir: str,
        use_gitignore: bool,
        include_patterns: str,
        exclude_patterns: str,
    ) -> None:
        with self.conn() as conn:
            conn.execute(
                """
                UPDATE directory_task_config
                SET source_dir = ?, use_gitignore = ?, include_patterns = ?, exclude_patterns = ?
                WHERE task_id = ?
                """,
                (source_dir, int(use_gitignore), include_patterns, exclude_patterns, task_id),
            )

    def update_software_config(
        self,
        task_id: int,
        *,
        script_version_id: int,
        backup_params_json: str,
        retention_count: int,
    ) -> None:
        with self.conn() as conn:
            conn.execute(
                """
                UPDATE software_task_config
                SET script_version_id = ?, backup_params_json = ?, retention_count = ?
                WHERE task_id = ?
                """,
                (script_version_id, backup_params_json, retention_count, task_id),
            )

    def set_enabled(self, task_id: int, enabled: bool) -> None:
        with self.conn() as conn:
            conn.execute(
                "UPDATE task SET enabled = ?, updated_at = ? WHERE id = ?",
                (int(enabled), utcnow_iso(), task_id),
            )

    def delete_task(self, task_id: int) -> None:
        with self.conn() as conn:
            conn.execute("DELETE FROM task WHERE id = ?", (task_id,))

    def list_enabled_with_schedule(self) -> list[dict]:
        with self.conn() as conn:
            rows = conn.execute(
                _TASK_SELECT
                + " WHERE t.enabled = 1 AND t.schedule_cron IS NOT NULL AND t.schedule_cron != ''"
            ).fetchall()
        return [row_to_dict(row) for row in rows]
