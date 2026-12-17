"""总览页。"""

from __future__ import annotations

from flask import Blueprint, render_template

from ..helpers import services

bp = Blueprint("dashboard", __name__)


@bp.route("/")
def index():
    svc = services()
    tasks = svc.ctx.tasks.list_tasks()
    recent_runs = svc.ctx.runs.recent_runs(8)
    recent_all = svc.ctx.runs.list_runs(limit=50)
    failed_runs = [run for run in recent_all if run["status"] == "failed"][:5]

    stats = {
        "task_total": len(tasks),
        "task_enabled": sum(1 for task in tasks if task["enabled"]),
        "directory_tasks": sum(1 for task in tasks if task["task_type"] == "directory"),
        "software_tasks": sum(1 for task in tasks if task["task_type"] == "software"),
        "storage_total": len(svc.ctx.storages.list_all()),
        "script_total": len(svc.ctx.scripts.list_scripts()),
        "running": sum(1 for run in recent_all if run["status"] == "running"),
    }
    return render_template(
        "dashboard.html",
        stats=stats,
        recent_runs=recent_runs,
        failed_runs=failed_runs,
    )
