"""执行记录与执行文件清单仓库。"""

from __future__ import annotations

from ..db import row_to_dict, utcnow_iso
from .base import BaseRepo

# 处于活动状态的执行：排队中或执行中。
_ACTIVE_STATUS_SQL = "('running', 'queued')"


class RunRepo(BaseRepo):
    """备份/恢复执行记录访问。"""

    def create_run(
        self,
        *,
        task_id: int,
        run_type: str,
        task_type: str,
        trigger_type: str,
        restore_backup_id: int | None = None,
        restore_target: str | None = None,
    ) -> int:
        with self.conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO run_record
                    (task_id, run_type, task_type, trigger_type, status, stage,
                     restore_backup_id, restore_target, started_at)
                VALUES (?, ?, ?, ?, 'queued', 'queued', ?, ?, ?)
                """,
                (
                    task_id,
                    run_type,
                    task_type,
                    trigger_type,
                    restore_backup_id,
                    restore_target,
                    utcnow_iso(),
                ),
            )
            return int(cur.lastrowid)

    def mark_run_running(self, run_id: int) -> None:
        """将排队中的执行标记为开始运行。"""
        with self.conn() as conn:
            conn.execute(
                "UPDATE run_record SET status = 'running', stage = 'preparing' WHERE id = ?",
                (run_id,),
            )

    def update_run(
        self,
        run_id: int,
        *,
        stage: str | None = None,
        log_path: str | None = None,
        summary: str | None = None,
    ) -> None:
        fields: list[str] = []
        params: list = []
        if stage is not None:
            fields.append("stage = ?")
            params.append(stage)
        if log_path is not None:
            fields.append("log_path = ?")
            params.append(log_path)
        if summary is not None:
            fields.append("summary = ?")
            params.append(summary)
        if not fields:
            return
        params.append(run_id)
        with self.conn() as conn:
            conn.execute(f"UPDATE run_record SET {', '.join(fields)} WHERE id = ?", params)

    def finish_run(
        self,
        run_id: int,
        *,
        status: str,
        duration_ms: int,
        error_stage: str | None = None,
        error_message: str | None = None,
        summary: str | None = None,
    ) -> None:
        with self.conn() as conn:
            conn.execute(
                """
                UPDATE run_record
                SET status = ?, finished_at = ?, duration_ms = ?,
                    error_stage = ?, error_message = ?, summary = COALESCE(?, summary)
                WHERE id = ?
                """,
                (status, utcnow_iso(), duration_ms, error_stage, error_message, summary, run_id),
            )

    def get_run(self, run_id: int) -> dict | None:
        with self.conn() as conn:
            row = conn.execute(
                """
                SELECT r.*, t.name AS task_name
                FROM run_record r
                LEFT JOIN task t ON t.id = r.task_id
                WHERE r.id = ?
                """,
                (run_id,),
            ).fetchone()
        return row_to_dict(row)

    @staticmethod
    def _run_filters(task_id: int | None, status: str | None) -> tuple[str, list]:
        """构造执行记录查询的 WHERE 子句与参数。"""
        clauses: list[str] = []
        params: list = []
        if task_id is not None:
            clauses.append("r.task_id = ?")
            params.append(task_id)
        if status is not None:
            clauses.append("r.status = ?")
            params.append(status)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        return where, params

    def list_runs(
        self,
        task_id: int | None = None,
        limit: int = 100,
        offset: int = 0,
        status: str | None = None,
    ) -> list[dict]:
        where, params = self._run_filters(task_id, status)
        sql = f"""
            SELECT r.*, t.name AS task_name
            FROM run_record r
            LEFT JOIN task t ON t.id = r.task_id
            {where}
            ORDER BY r.started_at DESC, r.id DESC LIMIT ? OFFSET ?
        """
        params.extend([limit, offset])
        with self.conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [row_to_dict(row) for row in rows]

    def count_runs(self, task_id: int | None = None, status: str | None = None) -> int:
        """统计符合条件的执行记录总数（用于分页）。"""
        where, params = self._run_filters(task_id, status)
        with self.conn() as conn:
            row = conn.execute(f"SELECT COUNT(*) AS n FROM run_record r{where}", params).fetchone()
        return int(row["n"])

    def has_active_run(self, task_id: int) -> bool:
        """判断任务是否存在活动中的执行（排队中或执行中）。"""
        with self.conn() as conn:
            row = conn.execute(
                f"SELECT COUNT(*) AS n FROM run_record WHERE task_id = ? AND status IN {_ACTIVE_STATUS_SQL}",
                (task_id,),
            ).fetchone()
        return int(row["n"]) > 0

    def fail_stale_running(self) -> int:
        """将残留的排队/运行中记录标记为失败（进程重启后不可能再有对应执行）。"""
        with self.conn() as conn:
            cur = conn.execute(
                f"""
                UPDATE run_record
                SET status = 'failed', finished_at = ?, duration_ms = 0,
                    error_stage = 'unknown',
                    error_message = '应用重启，执行被中断'
                WHERE status IN {_ACTIVE_STATUS_SQL}
                """,
                (utcnow_iso(),),
            )
            return int(cur.rowcount)

    def is_backup_restoring(self, backup_id: int) -> bool:
        """判断某软件备份是否正在恢复中（含排队中）。"""
        with self.conn() as conn:
            row = conn.execute(
                f"""
                SELECT COUNT(*) AS n FROM run_record
                WHERE restore_backup_id = ? AND run_type = 'restore' AND status IN {_ACTIVE_STATUS_SQL}
                """,
                (backup_id,),
            ).fetchone()
        return int(row["n"]) > 0

    def count_failed(self) -> int:
        with self.conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM run_record WHERE status = 'failed'"
            ).fetchone()
        return int(row["n"])

    def recent_runs(self, limit: int = 5) -> list[dict]:
        return self.list_runs(limit=limit)

    def add_files(self, run_id: int, files: list[dict]) -> None:
        """批量写入执行产物清单。"""
        if not files:
            return
        rows = [
            (run_id, item.get("rel_path", ""), int(item.get("size", 0)), item.get("action", "info"))
            for item in files
        ]
        with self.conn() as conn:
            conn.executemany(
                "INSERT INTO run_file (run_id, rel_path, size, action) VALUES (?, ?, ?, ?)",
                rows,
            )

    def list_files(self, run_id: int, limit: int = 2000, offset: int = 0) -> list[dict]:
        with self.conn() as conn:
            rows = conn.execute(
                "SELECT * FROM run_file WHERE run_id = ? ORDER BY id LIMIT ? OFFSET ?",
                (run_id, limit, offset),
            ).fetchall()
        return [row_to_dict(row) for row in rows]

    def count_files(self, run_id: int) -> int:
        with self.conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM run_file WHERE run_id = ?", (run_id,)
            ).fetchone()
        return int(row["n"])
