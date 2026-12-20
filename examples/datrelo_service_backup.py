#!/usr/bin/env python3
"""Datrelo 服务自身数据目录的备份与恢复脚本。

该脚本用于把当前 Datrelo 服务的数据目录导出为“软件备份”产物，
适合在 Datrelo 中注册后，周期性备份它自己的运行数据。

约定：
- ``--schema``：向标准输出返回 Datrelo 可识别的 JSON Schema。
- ``BACKUP_ACTION=backup``：把 Datrelo 数据目录导出到 ``BACKUP_DIR``。
- ``BACKUP_ACTION=restore``：从 ``BACKUP_DIR`` 读取备份并恢复到目标目录。
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

EXPORT_ROOT = "datrelo_data"
METADATA_FILE = "metadata.json"

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["backup"],
    "properties": {
        "backup": {
            "type": "object",
            "title": "备份参数",
            "properties": {
                "data_dir": {
                    "type": "string",
                    "title": "Datrelo 数据目录",
                    "description": "当前 Datrelo 服务使用的数据目录绝对路径，通常包含 datrelo.db、scripts/、logs/ 和 secret.key",
                },
                "include_logs": {
                    "type": "boolean",
                    "title": "包含日志目录",
                    "description": "是否备份 logs/ 目录中的执行日志",
                    "default": True,
                },
                "include_tmp": {
                    "type": "boolean",
                    "title": "包含临时目录",
                    "description": "是否备份 tmp/ 目录中的临时文件，默认不建议启用",
                    "default": False,
                },
                "include_manifest": {
                    "type": "boolean",
                    "title": "生成元数据清单",
                    "description": "是否额外写出 metadata.json，记录本次导出的文件与参数",
                    "default": True,
                },
            },
            "required": ["data_dir"],
            "additionalProperties": False,
        },
        "restore": {
            "type": "object",
            "title": "恢复参数",
            "properties": {
                "target_data_dir": {
                    "type": "string",
                    "title": "恢复目标数据目录",
                    "description": "要恢复到的 Datrelo 数据目录绝对路径，建议先停止目标服务后再执行",
                },
                "overwrite": {
                    "type": "boolean",
                    "title": "覆盖已存在文件",
                    "description": "目标文件已存在时是否覆盖",
                    "default": True,
                },
                "replace_existing_entries": {
                    "type": "boolean",
                    "title": "替换同名顶层条目",
                    "description": "恢复前删除目标目录中同名的顶层文件或目录，便于获得更干净的还原结果",
                    "default": False,
                },
                "restore_logs": {
                    "type": "boolean",
                    "title": "恢复日志目录",
                    "description": "是否恢复 logs/ 目录，默认关闭以避免覆盖当前运行日志",
                    "default": False,
                },
                "restore_tmp": {
                    "type": "boolean",
                    "title": "恢复临时目录",
                    "description": "是否恢复 tmp/ 目录，通常保持关闭即可",
                    "default": False,
                },
            },
            "required": ["target_data_dir"],
            "additionalProperties": False,
        },
    },
    "additionalProperties": False,
}


def _load_config() -> dict:
    """读取 Datrelo 注入的配置文件。"""

    config_path = os.environ.get("BACKUP_CONFIG_FILE")
    if not config_path:
        raise SystemExit("缺少环境变量 BACKUP_CONFIG_FILE")
    return json.loads(Path(config_path).read_text(encoding="utf-8"))


def _copy_sqlite_snapshot(source: Path, target: Path) -> None:
    """使用 SQLite backup API 导出一致性快照，适合在线备份当前服务。"""

    source_conn = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target_conn = sqlite3.connect(target)
        try:
            source_conn.backup(target_conn)
        finally:
            target_conn.close()
    finally:
        source_conn.close()


def _remove_path(path: Path) -> None:
    """删除文件或目录。"""

    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def _copy_tree(source: Path, target: Path, *, overwrite: bool) -> int:
    """递归复制目录，返回实际复制的文件数量。"""

    target.mkdir(parents=True, exist_ok=True)
    copied = 0
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        destination = target / relative
        if path.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and not overwrite:
            continue
        shutil.copy2(path, destination)
        copied += 1
    return copied


def _write_metadata(
    backup_dir: Path,
    *,
    source_data_dir: Path,
    exported_entries: list[str],
    skipped_entries: list[str],
    backup_params: dict,
) -> None:
    """写出备份清单，方便后续审计与恢复确认。"""

    metadata = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_data_dir": str(source_data_dir),
        "export_root": EXPORT_ROOT,
        "task_id": os.environ.get("BACKUP_TASK_ID", ""),
        "run_id": os.environ.get("BACKUP_RUN_ID", ""),
        "backup_params": backup_params,
        "exported_entries": exported_entries,
        "skipped_entries": skipped_entries,
    }
    (backup_dir / METADATA_FILE).write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _run_backup(config: dict) -> int:
    """导出 Datrelo 数据目录。"""

    params = config.get("backup", {})
    data_dir = Path(params["data_dir"]).expanduser()
    if not data_dir.is_dir():
        print(f"数据目录不存在：{data_dir}", file=sys.stderr)
        return 1

    source_db = data_dir / "datrelo.db"
    if not source_db.is_file():
        print(f"未找到 Datrelo 数据库文件：{source_db}", file=sys.stderr)
        return 1

    include_logs = params.get("include_logs", True)
    include_tmp = params.get("include_tmp", False)
    include_manifest = params.get("include_manifest", True)

    backup_dir = Path(os.environ["BACKUP_DIR"])
    export_dir = backup_dir / EXPORT_ROOT
    if export_dir.exists():
        shutil.rmtree(export_dir)
    export_dir.mkdir(parents=True, exist_ok=True)

    exported_entries: list[str] = []
    skipped_entries = []
    for entry in sorted(data_dir.iterdir(), key=lambda item: item.name):
        if entry.name == "logs" and not include_logs:
            skipped_entries.append(entry.name)
            continue
        if entry.name == "tmp" and not include_tmp:
            skipped_entries.append(entry.name)
            continue

        destination = export_dir / entry.name
        if entry.name == "datrelo.db":
            _copy_sqlite_snapshot(entry, destination)
            exported_entries.append(entry.name)
            continue
        if entry.is_dir():
            _copy_tree(entry, destination, overwrite=True)
            exported_entries.append(entry.name)
            continue
        if entry.is_file():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(entry, destination)
            exported_entries.append(entry.name)

    if include_manifest:
        _write_metadata(
            backup_dir,
            source_data_dir=data_dir,
            exported_entries=exported_entries,
            skipped_entries=skipped_entries,
            backup_params=params,
        )

    print(
        f"已导出 Datrelo 数据目录 {data_dir} 到 {export_dir}，"
        f"包含 {len(exported_entries)} 个顶层条目"
    )
    return 0


def _run_restore(config: dict) -> int:
    """从备份产物恢复 Datrelo 数据目录。"""

    params = config.get("restore", {})
    target_data_dir = Path(params["target_data_dir"]).expanduser()
    overwrite = params.get("overwrite", True)
    replace_existing_entries = params.get("replace_existing_entries", False)
    restore_logs = params.get("restore_logs", False)
    restore_tmp = params.get("restore_tmp", False)

    backup_dir = Path(os.environ["BACKUP_DIR"])
    export_dir = backup_dir / EXPORT_ROOT
    if not export_dir.is_dir():
        print(f"备份目录中未找到导出数据：{export_dir}", file=sys.stderr)
        return 1

    target_data_dir.mkdir(parents=True, exist_ok=True)
    restored_files = 0
    for entry in sorted(export_dir.iterdir(), key=lambda item: item.name):
        if entry.name == "logs" and not restore_logs:
            continue
        if entry.name == "tmp" and not restore_tmp:
            continue

        destination = target_data_dir / entry.name
        if replace_existing_entries and destination.exists():
            _remove_path(destination)

        if entry.is_dir():
            restored_files += _copy_tree(entry, destination, overwrite=overwrite)
            continue

        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and not overwrite:
            continue
        shutil.copy2(entry, destination)
        restored_files += 1

    print(f"已恢复 {restored_files} 个文件到 {target_data_dir}")
    return 0


def main() -> int:
    """脚本入口。"""

    if "--schema" in sys.argv:
        print(json.dumps(SCHEMA, ensure_ascii=False))
        return 0

    action = os.environ.get("BACKUP_ACTION", "backup")
    config = _load_config()
    if action == "backup":
        return _run_backup(config)
    if action == "restore":
        return _run_restore(config)
    print(f"未知的操作类型：{action}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
