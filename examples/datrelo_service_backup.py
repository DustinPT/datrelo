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

import io
import json
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

EXPORT_ROOT = "datrelo_data"
EXPORT_ARCHIVE = f"{EXPORT_ROOT}.tar.gz"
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


def _read_sqlite_snapshot_bytes(source: Path) -> bytes:
    """读取 SQLite 一致性快照字节，优先避免落地临时文件。"""

    source_conn = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        snapshot_conn = sqlite3.connect(":memory:")
        try:
            source_conn.backup(snapshot_conn)
            serialize = getattr(snapshot_conn, "serialize", None)
            if callable(serialize):
                return serialize()

            with tempfile.NamedTemporaryFile(suffix=".db") as temp_file:
                disk_conn = sqlite3.connect(temp_file.name)
                try:
                    snapshot_conn.backup(disk_conn)
                finally:
                    disk_conn.close()
                return Path(temp_file.name).read_bytes()
        finally:
            snapshot_conn.close()
    finally:
        source_conn.close()


def _remove_path(path: Path) -> None:
    """删除文件或目录。"""

    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def _add_bytes_to_tar(archive: tarfile.TarFile, arcname: str, data: bytes) -> None:
    """将内存中的字节内容写入 tar 包。"""

    info = tarfile.TarInfo(name=arcname)
    info.size = len(data)
    info.mtime = int(datetime.now(timezone.utc).timestamp())
    archive.addfile(info, io.BytesIO(data))


def _archive_member_relative_path(member_name: str) -> PurePosixPath | None:
    """返回归档内相对 EXPORT_ROOT 的安全路径。"""

    path = PurePosixPath(member_name)
    if path.is_absolute() or ".." in path.parts:
        return None
    if not path.parts or path.parts[0] != EXPORT_ROOT:
        return None
    if len(path.parts) == 1:
        return None
    return PurePosixPath(*path.parts[1:])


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
        "archive_file": EXPORT_ARCHIVE,
        "export_format": "tar.gz",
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
    archive_path = backup_dir / EXPORT_ARCHIVE
    if archive_path.exists():
        archive_path.unlink()

    exported_entries: list[str] = []
    skipped_entries = []
    with tarfile.open(archive_path, mode="w:gz", dereference=True) as archive:
        for entry in sorted(data_dir.iterdir(), key=lambda item: item.name):
            if entry.name == "logs" and not include_logs:
                skipped_entries.append(entry.name)
                continue
            if entry.name == "tmp" and not include_tmp:
                skipped_entries.append(entry.name)
                continue

            arcname = f"{EXPORT_ROOT}/{entry.name}"
            if entry.name == "datrelo.db":
                _add_bytes_to_tar(
                    archive,
                    arcname,
                    _read_sqlite_snapshot_bytes(entry),
                )
                exported_entries.append(entry.name)
                continue
            if entry.is_dir() or entry.is_file():
                archive.add(entry, arcname=arcname, recursive=True)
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
        f"已导出 Datrelo 数据目录 {data_dir} 到 {archive_path}，"
        f"包含 {len(exported_entries)} 个顶层条目"
    )
    return 0


def _restore_from_archive(
    archive_path: Path,
    *,
    target_data_dir: Path,
    overwrite: bool,
    replace_existing_entries: bool,
    restore_logs: bool,
    restore_tmp: bool,
) -> int:
    """从压缩归档恢复数据目录。"""

    restored_files = 0
    removed_entries: set[str] = set()
    with tarfile.open(archive_path, mode="r:*") as archive:
        for member in archive.getmembers():
            relative = _archive_member_relative_path(member.name)
            if relative is None:
                continue

            top_level_name = relative.parts[0]
            if top_level_name == "logs" and not restore_logs:
                continue
            if top_level_name == "tmp" and not restore_tmp:
                continue

            top_level_path = target_data_dir / top_level_name
            if replace_existing_entries and top_level_name not in removed_entries:
                if top_level_path.exists() or top_level_path.is_symlink():
                    _remove_path(top_level_path)
                removed_entries.add(top_level_name)

            destination = target_data_dir.joinpath(*relative.parts)
            if member.isdir():
                destination.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                continue

            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists() and not overwrite:
                continue

            extracted = archive.extractfile(member)
            if extracted is None:
                continue
            with extracted, destination.open("wb") as output:
                shutil.copyfileobj(extracted, output)
            restored_files += 1
    return restored_files


def _run_restore(config: dict) -> int:
    """从备份产物恢复 Datrelo 数据目录。"""

    params = config.get("restore", {})
    target_data_dir = Path(params["target_data_dir"]).expanduser()
    overwrite = params.get("overwrite", True)
    replace_existing_entries = params.get("replace_existing_entries", False)
    restore_logs = params.get("restore_logs", False)
    restore_tmp = params.get("restore_tmp", False)

    backup_dir = Path(os.environ["BACKUP_DIR"])
    archive_path = backup_dir / EXPORT_ARCHIVE
    if not archive_path.is_file():
        print(f"备份目录中未找到导出压缩包：{archive_path}", file=sys.stderr)
        return 1

    target_data_dir.mkdir(parents=True, exist_ok=True)
    restored_files = _restore_from_archive(
        archive_path,
        target_data_dir=target_data_dir,
        overwrite=overwrite,
        replace_existing_entries=replace_existing_entries,
        restore_logs=restore_logs,
        restore_tmp=restore_tmp,
    )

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
