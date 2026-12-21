"""执行调度与管理。

统一负责备份/恢复触发、同一任务的互斥控制、全局并发上限与排队、
后台线程执行以及执行记录收尾。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from ..context import AppContext
from .directory_sync_service import DirectorySyncService
from .errors import RunError
from .run_logger import RunLogger
from .software_run_service import SoftwareRunService
from .storage_service import StorageService


class BusyError(RuntimeError):
    """任务因并发限制被拒绝。"""


class ExecutionManager:
    """任务执行入口。"""

    def __init__(
        self,
        ctx: AppContext,
        storage_service: StorageService,
        dir_sync: DirectorySyncService,
        software_run: SoftwareRunService,
    ) -> None:
        self.ctx = ctx
        self.storage_service = storage_service
        self.dir_sync = dir_sync
        self.software_run = software_run
        # 活动任务集合：包含正在排队与正在执行的任务，用于同一任务的互斥。
        self._active: set[int] = set()
        # 全局并发槽位：超过上限的触发会在此排队等待，而不是被取消。
        self._max_concurrent_runs = ctx.config.max_concurrent_runs
        self._slots = threading.Semaphore(self._max_concurrent_runs)
        self._guard = threading.Lock()

    # ---- 互斥与排队控制 ----

    def is_running(self, task_id: int) -> bool:
        """任务是否处于活动状态（排队中或执行中）。"""
        with self._guard:
            return task_id in self._active

    def _claim(self, task_id: int) -> bool:
        """认领任务；若该任务已在排队或执行中则返回 False，避免重复入队。"""
        with self._guard:
            if task_id in self._active:
                return False
            self._active.add(task_id)
            return True

    def _release(self, task_id: int) -> None:
        with self._guard:
            self._active.discard(task_id)

    def _busy(self, task_id: int) -> bool:
        return self.is_running(task_id) or self.ctx.runs.has_active_run(task_id)

    # ---- 备份触发 ----

    def _reject_busy(
        self,
        task_id: int,
        run_type: str,
        task_type: str,
        trigger_type: str,
        **kwargs,
    ) -> None:
        """记录一次因同一任务重复触发而被跳过的执行，并抛出 BusyError。"""
        message = "任务已有执行在进行中（含排队中），本次触发已跳过"
        run_id = self.ctx.runs.create_run(
            task_id=task_id,
            run_type=run_type,
            task_type=task_type,
            trigger_type=trigger_type,
            **kwargs,
        )
        self.ctx.runs.finish_run(
            run_id,
            status="failed",
            duration_ms=0,
            error_stage="concurrency",
            error_message=message,
        )
        raise BusyError(message)

    def trigger_backup(self, task_id: int, trigger_type: str = "manual") -> int:
        """触发一次备份，返回执行记录 ID；超过全局并发上限时排队等待。"""
        task = self.ctx.tasks.get_task(task_id)
        if task is None:
            raise ValueError("任务不存在")

        # 互斥检查必须在创建执行记录之前完成：创建的记录本身状态为活动态，
        # 若先创建再做活动态检查会把本次触发误判为“已有执行在进行中”。
        if self._busy(task_id) or not self._claim(task_id):
            self._reject_busy(task_id, "backup", task["task_type"], trigger_type)

        run_id = self.ctx.runs.create_run(
            task_id=task_id,
            run_type="backup",
            task_type=task["task_type"],
            trigger_type=trigger_type,
        )
        thread = threading.Thread(
            target=self._execute_backup, args=(task_id, run_id), daemon=True
        )
        thread.start()
        return run_id

    def trigger_directory_restore(self, task_id: int, target_dir: str) -> int:
        """触发目录恢复；超过全局并发上限时排队等待。"""
        task = self.ctx.tasks.get_task(task_id)
        if task is None or task["task_type"] != "directory":
            raise ValueError("目录备份任务不存在")

        if self._busy(task_id) or not self._claim(task_id):
            self._reject_busy(task_id, "restore", "directory", "manual", restore_target=target_dir)

        run_id = self.ctx.runs.create_run(
            task_id=task_id,
            run_type="restore",
            task_type="directory",
            trigger_type="manual",
            restore_target=target_dir,
        )
        thread = threading.Thread(
            target=self._execute_directory_restore,
            args=(task_id, run_id, target_dir),
            daemon=True,
        )
        thread.start()
        return run_id

    def trigger_software_restore(
        self, task_id: int, backup_id: int, restore_params: dict
    ) -> int:
        """触发软件恢复；超过全局并发上限时排队等待。"""
        task = self.ctx.tasks.get_task(task_id)
        if task is None or task["task_type"] != "software":
            raise ValueError("软件备份任务不存在")

        backup = self.ctx.backups.get(backup_id)
        if backup is None or backup["task_id"] != task_id:
            raise ValueError("所选备份不存在")

        if self._busy(task_id) or not self._claim(task_id):
            self._reject_busy(task_id, "restore", "software", "manual", restore_backup_id=backup_id)

        run_id = self.ctx.runs.create_run(
            task_id=task_id,
            run_type="restore",
            task_type="software",
            trigger_type="manual",
            restore_backup_id=backup_id,
        )
        thread = threading.Thread(
            target=self._execute_software_restore,
            args=(task_id, run_id, backup_id, restore_params),
            daemon=True,
        )
        thread.start()
        return run_id

    # ---- 后台执行 ----

    def _new_logger(self, run_id: int) -> RunLogger:
        log_path = self.ctx.config.logs_dir / f"run_{run_id}.log"
        logger = RunLogger(log_path, self.ctx.config.log_max_bytes)
        self.ctx.runs.update_run(run_id, log_path=str(log_path))
        return logger

    def _finish(
        self,
        run_id: int,
        logger: RunLogger,
        started: float,
        result: dict | None,
        task_id: int,
    ) -> None:
        duration = int((time.monotonic() - started) * 1000)
        actions = (result or {}).get("actions") or []
        if actions:
            self.ctx.runs.add_files(run_id, actions)
        summary = (result or {}).get("summary") or {}
        self.ctx.runs.finish_run(
            run_id,
            status="success",
            duration_ms=duration,
            summary=json.dumps(summary, ensure_ascii=False),
        )
        logger.log(f"执行成功，耗时 {duration} ms")
        logger.close()
        self._release(task_id)

    def _fail(self, run_id: int, logger: RunLogger, started: float, exc: Exception, task_id: int) -> None:
        duration = int((time.monotonic() - started) * 1000)
        if isinstance(exc, RunError):
            stage = exc.stage
            message = str(exc)
        else:
            stage = "unknown"
            message = f"{type(exc).__name__}: {exc}"
        logger.log(f"执行失败（{stage}）：{message}")
        self.ctx.runs.finish_run(
            run_id,
            status="failed",
            duration_ms=duration,
            error_stage=stage,
            error_message=message,
        )
        logger.close()
        self._release(task_id)

    def _wait_for_slot(self, run_id: int, logger: RunLogger) -> None:
        """获取全局并发槽位；超过上限时保持“排队中”并在日志中说明。"""
        if not self._slots.acquire(blocking=False):
            logger.log(f"已达到全局并发上限（{self._max_concurrent_runs}），本次执行排队等待空闲槽位")
            self._slots.acquire()
            logger.log("已获得执行槽位，开始执行")
        self.ctx.runs.mark_run_running(run_id)

    def _execute_backup(self, task_id: int, run_id: int) -> None:
        logger = self._new_logger(run_id)
        self._wait_for_slot(run_id, logger)
        started = time.monotonic()
        try:
            task = self.ctx.tasks.get_task(task_id)
            if task is None:
                raise RunError("config", "任务不存在或已被删除")
            logger.log(f"开始执行备份任务：{task['name']}（{task['task_type']}）")
            self.ctx.runs.update_run(run_id, stage="connecting")
            backend = self.storage_service.build_backend_by_id(task["storage_config_id"])

            if task["task_type"] == "directory":
                self.ctx.runs.update_run(run_id, stage="sync")
                result = self.dir_sync.run_backup(task, backend, logger)
            else:
                version = self.ctx.scripts.get_version(task["script_version_id"])
                if version is None:
                    raise RunError("config", "任务绑定的脚本版本不存在")
                params = json.loads(task["backup_params_json"] or "{}")
                self.ctx.runs.update_run(run_id, stage="script")
                result = self.software_run.run_backup(
                    task, version, params, backend, run_id, logger
                )
            self._finish(run_id, logger, started, result, task_id)
        except Exception as exc:  # noqa: BLE001 - 统一记录执行失败
            self._fail(run_id, logger, started, exc, task_id)
        finally:
            self._slots.release()

    def _execute_directory_restore(self, task_id: int, run_id: int, target_dir: str) -> None:
        logger = self._new_logger(run_id)
        self._wait_for_slot(run_id, logger)
        started = time.monotonic()
        try:
            task = self.ctx.tasks.get_task(task_id)
            if task is None:
                raise RunError("config", "任务不存在或已被删除")
            logger.log(f"开始执行目录恢复，目标目录：{target_dir}")
            self.ctx.runs.update_run(run_id, stage="connecting")
            backend = self.storage_service.build_backend_by_id(task["storage_config_id"])
            self.ctx.runs.update_run(run_id, stage="sync")
            result = self.dir_sync.run_restore(task, backend, target_dir, logger)
            self._finish(run_id, logger, started, result, task_id)
        except Exception as exc:  # noqa: BLE001
            self._fail(run_id, logger, started, exc, task_id)
        finally:
            self._slots.release()

    def _execute_software_restore(
        self, task_id: int, run_id: int, backup_id: int, restore_params: dict
    ) -> None:
        logger = self._new_logger(run_id)
        self._wait_for_slot(run_id, logger)
        started = time.monotonic()
        try:
            task = self.ctx.tasks.get_task(task_id)
            if task is None:
                raise RunError("config", "任务不存在或已被删除")
            backup = self.ctx.backups.get(backup_id)
            if backup is None:
                raise RunError("config", "所选备份不存在")
            logger.log(f"开始执行软件恢复，备份 ID：{backup_id}")
            self.ctx.runs.update_run(run_id, stage="connecting")
            backend = self.storage_service.build_backend_by_id(task["storage_config_id"])
            self.ctx.runs.update_run(run_id, stage="download")
            result = self.software_run.run_restore(
                task, backup, restore_params, backend, run_id, logger
            )
            self._finish(run_id, logger, started, result, task_id)
        except Exception as exc:  # noqa: BLE001
            self._fail(run_id, logger, started, exc, task_id)
        finally:
            self._slots.release()
