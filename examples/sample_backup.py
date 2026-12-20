#!/usr/bin/env python3
"""Datrelo 示例备份脚本。

演示 Datrelo 备份脚本协议：
- ``--schema``：向标准输出返回 JSON Schema，必须声明 backup，restore 可选。
- ``BACKUP_ACTION=backup``：将指定目录打包复制到 ``BACKUP_DIR``。
- ``BACKUP_ACTION=restore``：从 ``BACKUP_DIR`` 读取产物并还原到目标目录。

本示例实现了完整的恢复能力，参数通过 ``BACKUP_CONFIG_FILE`` 指向的 JSON 文件传入。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["backup"],
    "properties": {
        "backup": {
            "type": "object",
            "title": "备份参数",
            "properties": {
                "source": {
                    "type": "string",
                    "title": "待备份目录",
                    "description": "需要备份的本地目录绝对路径",
                },
                "include_meta": {
                    "type": "boolean",
                    "title": "包含目录清单",
                    "description": "是否额外写出文件清单 manifest.json",
                    "default": True,
                },
            },
            "required": ["source"],
            "additionalProperties": False,
        },
        "restore": {
            "type": "object",
            "title": "恢复参数",
            "properties": {
                "target": {
                    "type": "string",
                    "title": "恢复目标目录",
                    "description": "将备份内容还原到的本地目录绝对路径",
                },
                "overwrite": {
                    "type": "boolean",
                    "title": "覆盖同名文件",
                    "default": True,
                },
            },
            "required": ["target"],
            "additionalProperties": False,
        },
    },
    "additionalProperties": False,
}


def _load_config() -> dict:
    config_path = os.environ.get("BACKUP_CONFIG_FILE")
    if not config_path:
        raise SystemExit("缺少环境变量 BACKUP_CONFIG_FILE")
    return json.loads(Path(config_path).read_text(encoding="utf-8"))


def _do_backup(config: dict) -> int:
    params = config.get("backup", {})
    source = Path(params["source"]).expanduser()
    if not source.is_dir():
        print(f"源目录不存在：{source}", file=sys.stderr)
        return 1

    backup_dir = Path(os.environ["BACKUP_DIR"])
    destination = backup_dir / "data"
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination, symlinks=False)

    manifest = [
        str(path.relative_to(destination))
        for path in sorted(destination.rglob("*"))
        if path.is_file()
    ]
    if params.get("include_meta", True):
        (backup_dir / "manifest.json").write_text(
            json.dumps({"files": manifest, "source": str(source)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    print(f"已备份 {len(manifest)} 个文件到 {backup_dir}")
    return 0


def _do_restore(config: dict) -> int:
    params = config.get("restore", {})
    target = Path(params["target"]).expanduser()
    overwrite = params.get("overwrite", True)

    backup_dir = Path(os.environ["BACKUP_DIR"])
    source = backup_dir / "data"
    if not source.is_dir():
        print(f"备份目录中未找到数据：{source}", file=sys.stderr)
        return 1

    target.mkdir(parents=True, exist_ok=True)
    restored = 0
    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(source)
        destination = target / relative
        if destination.exists() and not overwrite:
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        restored += 1
    print(f"已恢复 {restored} 个文件到 {target}")
    return 0


def main() -> int:
    if "--schema" in sys.argv:
        print(json.dumps(SCHEMA, ensure_ascii=False))
        return 0

    action = os.environ.get("BACKUP_ACTION", "backup")
    config = _load_config()
    if action == "backup":
        return _do_backup(config)
    if action == "restore":
        return _do_restore(config)
    print(f"未知的操作类型：{action}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
