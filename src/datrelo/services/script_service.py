"""脚本管理与版本注册服务。"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from ..context import AppContext
from .schema_service import (
    SchemaError,
    build_form_fields,
    fetch_schema,
    get_group_schema,
    supports_restore,
    validate_schema,
)


class ScriptService:
    """Python 备份脚本的上传、Schema 校验与版本管理。"""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx

    def list_scripts(self) -> list[dict]:
        return self.ctx.scripts.list_scripts()

    def get_script(self, script_id: int) -> dict | None:
        return self.ctx.scripts.get_script(script_id)

    def list_versions(self, script_id: int) -> list[dict]:
        return self.ctx.scripts.list_versions(script_id)

    def get_version(self, version_id: int) -> dict | None:
        return self.ctx.scripts.get_version(version_id)

    def delete_script(self, script_id: int) -> None:
        versions = self.ctx.scripts.list_versions(script_id)
        for version in versions:
            if self.ctx.scripts.count_version_references(version["id"]) > 0:
                raise ValueError("该脚本版本仍被备份任务引用，无法删除")
        self.ctx.scripts.delete_script(script_id)

    def create_script(
        self, *, name: str, description: str, filename: str, data: bytes
    ) -> int:
        """创建脚本并注册首个版本，返回版本 ID。"""
        if self.ctx.scripts.get_script_by_name(name):
            raise ValueError(f"脚本名称「{name}」已存在")
        script_id = self.ctx.scripts.create_script(name=name, description=description)
        try:
            return self._store_version(script_id, filename, data)
        except Exception:
            # 注册失败时回滚脚本记录
            self.ctx.scripts.delete_script(script_id)
            raise

    def add_version(self, script_id: int, *, filename: str, data: bytes) -> int:
        """为已有脚本添加新版本，返回版本 ID。"""
        if self.ctx.scripts.get_script(script_id) is None:
            raise ValueError("脚本不存在")
        return self._store_version(script_id, filename, data)

    def _store_version(self, script_id: int, filename: str, data: bytes) -> int:
        if not data:
            raise ValueError("脚本文件内容为空")
        suffix = Path(filename).suffix or ".py"
        if suffix != ".py":
            raise ValueError("一期仅支持上传 .py 脚本文件")

        # 1. 先写入临时文件并查询 Schema，校验通过后再落库
        tmp_path = self.ctx.config.tmp_dir / f"schema_probe_{uuid.uuid4().hex}.py"
        tmp_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path.write_bytes(data)
        try:
            schema = fetch_schema(
                self.ctx.config.python_bin,
                tmp_path,
                timeout=self.ctx.config.schema_timeout,
                max_bytes=self.ctx.config.schema_max_bytes,
            )
            validate_schema(schema)
        except SchemaError:
            raise
        finally:
            tmp_path.unlink(missing_ok=True)

        # 2. 计算版本号并保存脚本文件到受控目录
        latest = self.ctx.scripts.latest_version(script_id)
        next_version = (latest["version"] + 1) if latest else 1
        dest_dir = self.ctx.config.scripts_dir / str(script_id) / f"v{next_version}"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"backup{suffix}"
        dest.write_bytes(data)

        # 3. 记录版本
        return self.ctx.scripts.add_version(
            script_id,
            file_path=str(dest),
            schema_json=json.dumps(schema, ensure_ascii=False),
        )

    # ---- Schema 便捷读取 ----

    @staticmethod
    def parse_schema(version: dict) -> dict:
        return json.loads(version["schema_json"])

    def form_fields(self, version: dict, group: str) -> list[dict]:
        schema = self.parse_schema(version)
        group_schema = get_group_schema(schema, group, required=(group == "backup"))
        if group_schema is None:
            return []
        return build_form_fields(group_schema)

    def restore_supported(self, version: dict) -> bool:
        """判断指定脚本版本是否声明了恢复能力。"""
        return supports_restore(self.parse_schema(version))

    def version_script_path(self, version: dict) -> Path:
        return Path(version["file_path"])
