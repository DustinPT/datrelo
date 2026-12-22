"""应用内任务调度器。

使用 APScheduler 的后台调度器，根据任务的 cron 表达式注册定时作业，
应用启动时加载所有启用任务的计划，任务变更时重新加载。
"""

from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from ..context import AppContext
from .execution import BusyError, ExecutionManager

logger = logging.getLogger(__name__)


class TaskScheduler:
    """基于 cron 表达式触发备份任务。"""

    def __init__(self, ctx: AppContext, executor: ExecutionManager) -> None:
        self.ctx = ctx
        self.executor = executor
        self.scheduler = BackgroundScheduler()

    def start(self) -> None:
        self.reload()
        self.scheduler.start()
        logger.info("任务调度器已启动，已注册 %d 个定时任务", len(self.scheduler.get_jobs()))

    def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    def reload(self) -> None:
        """按数据库中的任务重新加载全部定时作业。"""
        # 首次启动时 APScheduler 尚未进入 running 状态，但依然支持预先装载作业。
        # 这样应用重启后可以立即从数据库恢复持久化的定时任务。
        for job in self.scheduler.get_jobs():
            job.remove()
        for task in self.ctx.tasks.list_enabled_with_schedule():
            self._add_job(task)

    def sync_task(self, task_id: int) -> None:
        """按任务当前状态增量同步单个定时作业。"""
        task = self.ctx.tasks.get_task(task_id)
        if task is None or not bool(task.get("enabled")):
            self.remove_task(task_id)
            return
        if not self._add_job(task):
            self.remove_task(task_id)

    def remove_task(self, task_id: int) -> None:
        """移除单个任务对应的定时作业。"""
        job = self.scheduler.get_job(self._job_id(task_id))
        if job is not None:
            job.remove()

    def _add_job(self, task: dict) -> bool:
        cron = (task.get("schedule_cron") or "").strip()
        if not cron:
            return False
        try:
            trigger = CronTrigger.from_crontab(cron)
        except ValueError:
            logger.warning("任务 %s 的 cron 表达式无效：%s", task["id"], cron)
            return False
        self.scheduler.add_job(
            self._trigger,
            trigger=trigger,
            args=[task["id"]],
            id=self._job_id(task["id"]),
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        return True

    def _job_id(self, task_id: int) -> str:
        """返回任务对应的 APScheduler 作业 ID。"""
        return f"task_{task_id}"

    def _trigger(self, task_id: int) -> None:
        try:
            self.executor.trigger_backup(task_id, trigger_type="schedule")
        except BusyError as exc:
            logger.info("任务 %s 本次调度被跳过：%s", task_id, exc)
        except Exception:  # noqa: BLE001 - 记录调度异常
            logger.exception("调度触发任务 %s 失败", task_id)
