"""恢复操作页面。"""

from __future__ import annotations

import json

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ...services import (
    BusyError,
    SchemaError,
    build_form_fields,
    get_group_schema,
    supports_restore,
    validate_params,
)
from ..helpers import PAGE_SIZE, paginate, parse_page, parse_params, services

bp = Blueprint("restore", __name__, url_prefix="/restore")


def _load_backup_schema(backup: dict) -> dict:
    """解析备份记录中的 Schema 快照。"""
    return json.loads(backup["schema_snapshot"])


def _backup_supports_restore(backup: dict) -> bool:
    """判断某份备份是否支持恢复。"""
    return supports_restore(_load_backup_schema(backup))


def _restorable_backups(backups: list[dict]) -> list[dict]:
    """筛选支持恢复的备份列表。"""
    return [backup for backup in backups if _backup_supports_restore(backup)]


@bp.route("/")
def index():
    svc = services()
    tasks = svc.ctx.tasks.list_tasks()
    software_tasks: list[dict] = []
    for task in tasks:
        if task["task_type"] != "software":
            continue
        restorable_count = len(_restorable_backups(svc.ctx.backups.list_by_task(task["id"])))
        if restorable_count <= 0:
            continue
        row = dict(task)
        row["restorable_backup_count"] = restorable_count
        software_tasks.append(row)
    return render_template(
        "restore.html",
        directory_tasks=[task for task in tasks if task["task_type"] == "directory"],
        software_tasks=software_tasks,
    )


@bp.route("/directory/<int:task_id>", methods=["GET", "POST"])
def directory_view(task_id: int):
    svc = services()
    task = svc.ctx.tasks.get_task(task_id)
    if task is None or task["task_type"] != "directory":
        flash("目录备份任务不存在", "error")
        return redirect(url_for("restore.index"))

    values = {"target_dir": task["source_dir"]}
    if request.method == "POST":
        values["target_dir"] = (request.form.get("target_dir") or "").strip()
        if not values["target_dir"]:
            flash("请填写恢复目标目录", "error")
        elif request.form.get("confirm") is None:
            flash("请确认恢复操作的影响后再提交", "error")
        else:
            try:
                run_id = svc.executor.trigger_directory_restore(task_id, values["target_dir"])
                flash("目录恢复已开始执行", "success")
                return redirect(url_for("runs.detail_view", run_id=run_id))
            except BusyError as exc:
                flash(str(exc), "error")
            except Exception as exc:  # noqa: BLE001
                flash(f"触发恢复失败：{exc}", "error")

    return render_template("restore_directory.html", task=task, values=values)


@bp.route("/software/<int:task_id>")
def software_task_view(task_id: int):
    svc = services()
    task = svc.ctx.tasks.get_task(task_id)
    if task is None or task["task_type"] != "software":
        flash("软件备份任务不存在", "error")
        return redirect(url_for("restore.index"))
    # 可恢复性取决于备份的 Schema 快照，需先全量筛选后再分页展示。
    restorable = _restorable_backups(svc.ctx.backups.list_by_task(task_id))
    total = len(restorable)
    if total == 0:
        flash("该任务暂无可恢复的历史备份", "error")
        return redirect(url_for("restore.index"))
    page, total_pages, offset = paginate(total, parse_page(request.args.get("page")))
    backups = restorable[offset : offset + PAGE_SIZE]
    return render_template(
        "restore_software_list.html",
        task=task,
        backups=backups,
        total=total,
        page=page,
        total_pages=total_pages,
    )


@bp.route("/software/backup/<int:backup_id>", methods=["GET", "POST"])
def software_backup_view(backup_id: int):
    svc = services()
    backup = svc.ctx.backups.get(backup_id)
    if backup is None:
        flash("所选备份不存在", "error")
        return redirect(url_for("restore.index"))
    if not _backup_supports_restore(backup):
        flash("该备份对应的脚本版本不支持恢复", "error")
        return redirect(url_for("restore.software_task_view", task_id=backup["task_id"]))

    task = svc.ctx.tasks.get_task(backup["task_id"])
    version = svc.scripts.get_version(backup["script_version_id"])
    schema = _load_backup_schema(backup)
    restore_schema = get_group_schema(schema, "restore", required=True)
    fields = build_form_fields(restore_schema)
    backup_params = json.loads(backup["backup_params_json"])

    if request.method == "POST":
        try:
            raw = parse_params(request.form, restore_schema)
            params = validate_params(restore_schema, raw)
            run_id = svc.executor.trigger_software_restore(backup["task_id"], backup_id, params)
            flash("软件恢复已开始执行", "success")
            return redirect(url_for("runs.detail_view", run_id=run_id))
        except SchemaError as exc:
            flash(str(exc), "error")
        except BusyError as exc:
            flash(str(exc), "error")
        except Exception as exc:  # noqa: BLE001
            flash(f"触发恢复失败：{exc}", "error")

    return render_template(
        "restore_software.html",
        task=task,
        backup=backup,
        version=version,
        fields=fields,
        backup_params=backup_params,
        values={},
    )
