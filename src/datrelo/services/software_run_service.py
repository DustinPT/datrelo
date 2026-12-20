"""软件数据备份与恢复的脚本执行逻辑。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from ..context import AppContext
from ..storage import StorageBackend, StorageError, join_key, normalize_prefix
from .errors import RunError
from .schema_service import supports_restore

# 单次日志中记录脚本输出的最大字节数
_OUTPUT_LIMIT = 64 * 1024


class SoftwareRunService:
    """按脚本执行协议运行软件备份与恢复脚本。"""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx

    # ---- 备份 ----

    def run_backup(
        self,
        task: dict,
        version: dict,
        backup_params: dict,
        backend: StorageBackend,
        run_id: int,
        logger,
    ) -> dict:
        """执行一次软件数据备份。"""
        tmp_dir = self.ctx.config.tmp_dir / f"backup_{run_id}"
        config_file = self.ctx.config.tmp_dir / f"backup_{run_id}.json"
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        tmp_dir.mkdir(parents=True, exist_ok=True)

        script_path = Path(version["file_path"])
        if not script_path.is_file():
            raise RunError("config", f"脚本文件不存在：{script_path}")

        backup_dir_name = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{run_id}"
        remote_prefix = join_key(normalize_prefix(task["remote_path"]), backup_dir_name)

        try:
            config_file.write_text(
                json.dumps({"backup": backup_params, "restore": {}}, ensure_ascii=False),
                encoding="utf-8",
            )
            logger.log(f"准备备份目录：{tmp_dir}")
            logger.log(f"远端备份前缀：{remote_prefix}")

            self._run_script(
                script_path=script_path,
                action="backup",
                work_dir=tmp_dir,
                task_id=task["id"],
                run_id=run_id,
                config_file=config_file,
                logger=logger,
            )

            files = self._collect_files(tmp_dir)
            if not files:
                logger.log("警告：脚本未生成任何备份产物")
            total_size = sum(size for _, _, size in files)

            logger.log(f"开始上传 {len(files)} 个文件到远端")
            uploaded: list[dict] = []
            for rel, path, size in files:
                key = join_key(remote_prefix, rel)
                try:
                    backend.upload_file(path, key)
                except StorageError as exc:
                    raise RunError("upload", str(exc)) from exc
                uploaded.append(
                    {"rel_path": rel, "size": size, "action": "uploaded"}
                )
            logger.log("备份产物上传完成")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            config_file.unlink(missing_ok=True)

        backup_id = self.ctx.backups.create(
            task_id=task["id"],
            run_id=run_id,
            script_version_id=version["id"],
            schema_snapshot=version["schema_json"],
            backup_params_json=json.dumps(backup_params, ensure_ascii=False),
            remote_prefix=remote_prefix,
            file_count=len(uploaded),
            total_size=total_size,
        )
        logger.log(f"已保存备份记录（ID={backup_id}），文件 {len(uploaded)} 个，共 {total_size} 字节")

        self._cleanup_old_backups(task, backup_id, backend, logger)

        summary = {
            "backup_id": backup_id,
            "files": len(uploaded),
            "total_size": total_size,
        }
        return {"actions": uploaded, "summary": summary}

    def _cleanup_old_backups(
        self, task: dict, current_backup_id: int, backend: StorageBackend, logger
    ) -> None:
        """按任务的保留数量清理最旧的成功备份。"""
        retention = int(task.get("retention_count") or 0)
        if retention <= 0:
            logger.log("保留数量为 0，跳过自动清理")
            return

        backups = self.ctx.backups.list_by_task(task["id"])
        for backup in backups[retention:]:
            if backup["id"] == current_backup_id:
                continue
            if self.ctx.runs.is_backup_restoring(backup["id"]):
                logger.log(f"备份 {backup['id']} 正在恢复中，跳过清理")
                continue
            logger.log(f"清理最旧备份 {backup['id']}（{backup['remote_prefix']}）")
            try:
                backend.delete_prefix(backup["remote_prefix"] + "/")
            except StorageError as exc:
                logger.log(f"清理远端备份失败：{exc}")
                continue
            self.ctx.backups.delete(backup["id"])

    # ---- 恢复 ----

    def run_restore(
        self,
        task: dict,
        backup: dict,
        restore_params: dict,
        backend: StorageBackend,
        run_id: int,
        logger,
    ) -> dict:
        """使用所选备份执行一次软件数据恢复。"""
        version = self.ctx.scripts.get_version(backup["script_version_id"])
        if version is None:
            raise RunError("config", "所选备份对应的脚本版本已不存在")

        script_path = Path(version["file_path"])
        if not script_path.is_file():
            raise RunError("config", f"脚本文件不存在：{script_path}")

        backup_params = json.loads(backup["backup_params_json"])
        if not supports_restore(json.loads(backup["schema_snapshot"])):
            raise RunError("config", "所选备份对应的脚本版本不支持恢复")
        prefix = normalize_prefix(backup["remote_prefix"])

        tmp_dir = self.ctx.config.tmp_dir / f"restore_{run_id}"
        config_file = self.ctx.config.tmp_dir / f"restore_{run_id}.json"
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        tmp_dir.mkdir(parents=True, exist_ok=True)

        actions: list[dict] = []
        try:
            logger.log(f"开始下载备份到临时目录：{tmp_dir}")
            try:
                for obj in backend.list_objects(prefix + "/"):
                    rel = obj.key[len(prefix) + 1 :]
                    if not rel or rel.endswith("/"):
                        continue
                    dest = tmp_dir / rel
                    backend.download_file(obj.key, dest)
                    actions.append(
                        {"rel_path": rel, "size": int(obj.size), "action": "downloaded"}
                    )
            except StorageError as exc:
                raise RunError("download", str(exc)) from exc
            logger.log(f"已下载 {len(actions)} 个备份文件")

            config_file.write_text(
                json.dumps(
                    {"backup": backup_params, "restore": restore_params}, ensure_ascii=False
                ),
                encoding="utf-8",
            )

            self._run_script(
                script_path=script_path,
                action="restore",
                work_dir=tmp_dir,
                task_id=task["id"],
                run_id=run_id,
                config_file=config_file,
                logger=logger,
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            config_file.unlink(missing_ok=True)

        summary = {"restored_files": len(actions)}
        return {"actions": actions, "summary": summary}

    # ---- 公共 ----

    def _run_script(
        self,
        *,
        script_path: Path,
        action: str,
        work_dir: Path,
        task_id: int,
        run_id: int,
        config_file: Path,
        logger,
    ) -> None:
        env = os.environ.copy()
        env.update(
            {
                "BACKUP_ACTION": action,
                "BACKUP_DIR": str(work_dir),
                "BACKUP_TASK_ID": str(task_id),
                "BACKUP_RUN_ID": str(run_id),
                "BACKUP_CONFIG_FILE": str(config_file),
            }
        )
        logger.log(f"启动脚本：{script_path}（action={action}）")
        start = time.monotonic()
        try:
            proc = subprocess.run(
                [self.ctx.config.python_bin, str(script_path)],
                cwd=str(work_dir),
                env=env,
                capture_output=True,
                timeout=self.ctx.config.script_timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise RunError(
                "script", f"脚本执行超时（超过 {self.ctx.config.script_timeout} 秒）"
            ) from exc
        except OSError as exc:
            raise RunError("script", f"无法启动脚本：{exc}") from exc

        elapsed = time.monotonic() - start
        if proc.stdout:
            logger.log("[stdout] " + proc.stdout.decode("utf-8", errors="replace")[:_OUTPUT_LIMIT])
        if proc.stderr:
            logger.log("[stderr] " + proc.stderr.decode("utf-8", errors="replace")[:_OUTPUT_LIMIT])
        logger.log(f"脚本退出码 {proc.returncode}，耗时 {elapsed:.2f}s")

        if proc.returncode != 0:
            raise RunError("script", f"脚本执行失败（退出码 {proc.returncode}）")

    @staticmethod
    def _collect_files(root: Path) -> list[tuple[str, Path, int]]:
        """递归收集目录中的全部文件。"""
        files: list[tuple[str, Path, int]] = []
        for current, _dirs, names in os.walk(root):
            current_path = Path(current)
            for name in names:
                path = current_path / name
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                files.append((path.relative_to(root).as_posix(), path, size))
        files.sort(key=lambda item: item[0])
        return files
