"""恢复操作页面。"""

from __future__ import annotations

import json

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ...services import BusyError, SchemaError, build_form_fields, validate_params
from ..helpers import parse_params, services

bp = Blueprint("restore", __name__, url_prefix="/restore")


@bp.route("/")
def index():
    svc = services()
    tasks = svc.ctx.tasks.list_tasks()
    return render_template(
        "restore.html",
        directory_tasks=[task for task in tasks if task["task_type"] == "directory"],
        software_tasks=[task for task in tasks if task["task_type"] == "software"],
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
    backups = svc.ctx.backups.list_by_task(task_id)
    return render_template("restore_software_list.html", task=task, backups=backups)


@bp.route("/software/backup/<int:backup_id>", methods=["GET", "POST"])
def software_backup_view(backup_id: int):
    svc = services()
    backup = svc.ctx.backups.get(backup_id)
    if backup is None:
        flash("所选备份不存在", "error")
        return redirect(url_for("restore.index"))

    task = svc.ctx.tasks.get_task(backup["task_id"])
    version = svc.scripts.get_version(backup["script_version_id"])
    schema = json.loads(backup["schema_snapshot"])
    restore_schema = schema["properties"]["restore"]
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
