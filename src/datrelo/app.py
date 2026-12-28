"""Datrelo Web 应用工厂。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from flask import Flask, flash, redirect, request, url_for

from . import __version__
from .config import Config
from .context import AppContext
from .db import init_db
from .services import (
    DirectorySyncService,
    ExecutionManager,
    ScriptService,
    SoftwareRunService,
    StorageService,
    TaskScheduler,
)

WEB_DIR = Path(__file__).parent / "web"

logger = logging.getLogger(__name__)


@dataclass
class Services:
    """应用服务集合，挂载到 Flask 应用扩展中供视图使用。"""

    ctx: AppContext
    storage: StorageService
    scripts: ScriptService
    dir_sync: DirectorySyncService
    software_run: SoftwareRunService
    executor: ExecutionManager
    scheduler: TaskScheduler


def create_app(config: Config | None = None, *, enable_scheduler: bool = True) -> Flask:
    """创建并配置 Flask 应用。"""
    config = config or Config()
    config.ensure_dirs()
    init_db(config.db_path)

    ctx = AppContext(config)
    # 进程重启后不可能存在仍在进行的执行，回收残留 running 记录，避免任务被永久判定为“忙”。
    stale = ctx.runs.fail_stale_running()
    if stale:
        logger.warning("已回收 %d 条残留的 running 执行记录", stale)
    storage_service = StorageService(ctx)
    script_service = ScriptService(ctx)
    dir_sync = DirectorySyncService(ctx)
    software_run = SoftwareRunService(ctx)
    executor = ExecutionManager(ctx, storage_service, dir_sync, software_run)
    scheduler = TaskScheduler(ctx, executor)

    app = Flask(
        __name__,
        template_folder=str(WEB_DIR / "templates"),
        static_folder=str(WEB_DIR / "static"),
    )
    app.secret_key = config.session_secret
    app.json.ensure_ascii = False

    services = Services(
        ctx=ctx,
        storage=storage_service,
        scripts=script_service,
        dir_sync=dir_sync,
        software_run=software_run,
        executor=executor,
        scheduler=scheduler,
    )
    app.extensions["datrelo"] = services

    from .web import register_blueprints
    from .web.helpers import register_template_helpers
    from .web.routes.auth import reset_login_throttle

    reset_login_throttle()
    register_template_helpers(app)
    register_blueprints(app)

    @app.before_request
    def _require_login():
        """全局登录保护：除登录/登出接口与静态资源外，未登录访问一律跳转登录页。"""
        from .web.routes.auth import is_authenticated

        if request.endpoint in ("auth.login", "auth.logout", "static"):
            return None
        if is_authenticated():
            return None
        if request.method == "GET":
            target = request.full_path if request.query_string else request.path
            return redirect(url_for("auth.login", next=target))
        flash("请先登录后再操作", "error")
        return redirect(url_for("auth.login"))

    if enable_scheduler:
        scheduler.start()
        import atexit

        atexit.register(scheduler.shutdown)

    logger.info("Datrelo v%s 应用已初始化，数据目录：%s", __version__, config.data_dir)
    return app
