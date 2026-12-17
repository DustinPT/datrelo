"""脚本与脚本版本仓库。"""

from __future__ import annotations

from ..db import row_to_dict, utcnow_iso
from .base import BaseRepo


class ScriptRepo(BaseRepo):
    """脚本及版本的存储访问。"""

    def list_scripts(self) -> list[dict]:
        """列出全部脚本，并附带最新版本号。"""
        with self.conn() as conn:
            rows = conn.execute(
                """
                SELECT s.*,
                       (SELECT MAX(version) FROM script_version v WHERE v.script_id = s.id)
                           AS latest_version,
                       (SELECT MAX(id) FROM script_version v WHERE v.script_id = s.id)
                           AS latest_version_id
                FROM script s
                ORDER BY s.name COLLATE NOCASE
                """
            ).fetchall()
        return [row_to_dict(row) for row in rows]

    def get_script(self, script_id: int) -> dict | None:
        with self.conn() as conn:
            row = conn.execute("SELECT * FROM script WHERE id = ?", (script_id,)).fetchone()
        return row_to_dict(row)

    def get_script_by_name(self, name: str) -> dict | None:
        with self.conn() as conn:
            row = conn.execute("SELECT * FROM script WHERE name = ?", (name,)).fetchone()
        return row_to_dict(row)

    def create_script(self, *, name: str, description: str) -> int:
        now = utcnow_iso()
        with self.conn() as conn:
            cur = conn.execute(
                "INSERT INTO script (name, description, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (name, description, now, now),
            )
            return int(cur.lastrowid)

    def update_script(self, script_id: int, *, name: str, description: str) -> None:
        with self.conn() as conn:
            conn.execute(
                "UPDATE script SET name = ?, description = ?, updated_at = ? WHERE id = ?",
                (name, description, utcnow_iso(), script_id),
            )

    def delete_script(self, script_id: int) -> None:
        with self.conn() as conn:
            conn.execute("DELETE FROM script WHERE id = ?", (script_id,))

    def list_versions(self, script_id: int) -> list[dict]:
        with self.conn() as conn:
            rows = conn.execute(
                "SELECT * FROM script_version WHERE script_id = ? ORDER BY version DESC",
                (script_id,),
            ).fetchall()
        return [row_to_dict(row) for row in rows]

    def get_version(self, version_id: int) -> dict | None:
        with self.conn() as conn:
            row = conn.execute(
                "SELECT * FROM script_version WHERE id = ?", (version_id,)
            ).fetchone()
        return row_to_dict(row)

    def latest_version(self, script_id: int) -> dict | None:
        with self.conn() as conn:
            row = conn.execute(
                "SELECT * FROM script_version WHERE script_id = ? ORDER BY version DESC LIMIT 1",
                (script_id,),
            ).fetchone()
        return row_to_dict(row)

    def add_version(self, script_id: int, *, file_path: str, schema_json: str) -> int:
        """新增一个脚本版本，版本号自增。"""
        with self.conn() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS v FROM script_version WHERE script_id = ?",
                (script_id,),
            ).fetchone()
            next_version = int(row["v"]) + 1
            cur = conn.execute(
                """
                INSERT INTO script_version (script_id, version, file_path, schema_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (script_id, next_version, file_path, schema_json, utcnow_iso()),
            )
            return int(cur.lastrowid)

    def count_version_references(self, version_id: int) -> int:
        """统计引用该版本的软件任务数量。"""
        with self.conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM software_task_config WHERE script_version_id = ?",
                (version_id,),
            ).fetchone()
        return int(row["n"])
