"""备份任务管理页面。"""

from __future__ import annotations

import json

from apscheduler.triggers.cron import CronTrigger
from flask import Blueprint, flash, redirect, render_template, request, url_for

from ...services import BusyError, SchemaError, supports_restore, validate_params
from ..helpers import PAGE_SIZE, paginate, parse_page, parse_params, services

bp = Blueprint("tasks", __name__, url_prefix="/tasks")


DEFAULT_DIRECTORY_EXCLUDE_PATTERNS = "\n".join(
    [
        ".DS_Store",
        "._*",
        ".Spotlight-V100/",
        ".Trashes/",
        "Thumbs.db",
        "desktop.ini",
    ]
)


# ---- 辅助 ----

def _version_options(svc) -> list[dict]:
    """构建脚本版本选项，附带 backup 参数的表单元数据。"""
    options: list[dict] = []
    for script in svc.scripts.list_scripts():
        for version in svc.scripts.list_versions(script["id"]):
            schema = svc.scripts.parse_schema(version)
            options.append(
                {
                    "version_id": version["id"],
                    "label": f"{script['name']} v{version['version']}",
                    "script_name": script["name"],
                    "version_no": version["version"],
                    "fields": svc.scripts.form_fields(version, "backup"),
                    "schema": schema["properties"]["backup"],
                }
            )
    return options


def _default_values(task_type: str) -> dict:
    """构建任务表单默认值。"""
    values = {
        "enabled": True,
        "name": "",
        "schedule_cron": "",
        "storage_config_id": "",
        "remote_path": "",
    }
    if task_type == "directory":
        values.update(
            {
                "source_dir": "",
                "use_gitignore": True,
                "include_patterns": "",
                "exclude_patterns": DEFAULT_DIRECTORY_EXCLUDE_PATTERNS,
            }
        )
    else:
        values.update({"script_version_id": "", "retention_count": "0"})
    return values


def _collect_values(task_type: str) -> dict:
    values = {
        "name": (request.form.get("name") or "").strip(),
        "enabled": request.form.get("enabled") is not None,
        "schedule_cron": (request.form.get("schedule_cron") or "").strip(),
        "storage_config_id": (request.form.get("storage_config_id") or "").strip(),
        "remote_path": (request.form.get("remote_path") or "").strip(),
    }
    if task_type == "directory":
        values.update(
            {
                "source_dir": (request.form.get("source_dir") or "").strip(),
                "use_gitignore": request.form.get("use_gitignore") is not None,
                "include_patterns": request.form.get("include_patterns") or "",
                "exclude_patterns": request.form.get("exclude_patterns") or "",
            }
        )
    else:
        values.update(
            {
                "script_version_id": (request.form.get("script_version_id") or "").strip(),
                "retention_count": (request.form.get("retention_count") or "0").strip(),
            }
        )
    return values


def _validate_common(values: dict, storages: list[dict]) -> list[str]:
    errors: list[str] = []
    if not values["name"]:
        errors.append("任务名称不能为空")
    storage_ids = {str(item["id"]) for item in storages}
    if not values["storage_config_id"] or values["storage_config_id"] not in storage_ids:
        errors.append("请选择有效的存储配置")
    if not values["remote_path"]:
        errors.append("远端目标路径不能为空")
    if values["schedule_cron"]:
        try:
            CronTrigger.from_crontab(values["schedule_cron"])
        except ValueError as exc:
            errors.append(f"定时表达式无效：{exc}")
    return errors


def _validate_directory(values: dict) -> list[str]:
    errors: list[str] = []
    if not values["source_dir"]:
        errors.append("本地源目录不能为空")
    return errors


def _software_params(svc, values: dict, version_options: list[dict]) -> dict:
    version_id = values["script_version_id"]
    option = next((o for o in version_options if str(o["version_id"]) == version_id), None)
    if option is None:
        raise SchemaError("请选择有效的脚本版本")
    raw = parse_params(request.form, option["schema"])
    return validate_params(option["schema"], raw)


def _validate_retention(values: dict) -> list[str]:
    try:
        retention = int(values["retention_count"] or "0")
    except ValueError:
        return ["保留数量必须是整数"]
    if retention < 0:
        return ["保留数量不能为负数"]
    return []


# ---- 视图 ----

@bp.route("/")
def list_view():
    svc = services()
    tasks = svc.ctx.tasks.list_tasks()
    return render_template("task_list.html", tasks=tasks)


@bp.route("/new", methods=["GET", "POST"])
def new_view():
    svc = services()
    task_type = request.values.get("type", "directory")
    if task_type not in ("directory", "software"):
        task_type = "directory"

    storages = svc.ctx.storages.list_all()
    version_options = _version_options(svc)
    values = _default_values(task_type)
    errors: list[str] = []

    if request.method == "POST":
        values = _collect_values(task_type)
        errors = _validate_common(values, storages)
        if task_type == "directory":
            errors += _validate_directory(values)
            params_json = "{}"
            version_id = None
        else:
            errors += _validate_retention(values)
            try:
                params = _software_params(svc, values, version_options)
                params_json = json.dumps(params, ensure_ascii=False)
                version_id = int(values["script_version_id"])
            except (SchemaError, ValueError) as exc:
                errors.append(str(exc))
                params_json = "{}"
                version_id = None

        if not errors:
            try:
                if task_type == "directory":
                    task_id = svc.ctx.tasks.create_directory_task(
                        name=values["name"],
                        enabled=values["enabled"],
                        schedule_cron=values["schedule_cron"] or None,
                        storage_config_id=int(values["storage_config_id"]),
                        remote_path=values["remote_path"],
                        source_dir=values["source_dir"],
                        use_gitignore=values["use_gitignore"],
                        include_patterns=values["include_patterns"],
                        exclude_patterns=values["exclude_patterns"],
                    )
                else:
                    task_id = svc.ctx.tasks.create_software_task(
                        name=values["name"],
                        enabled=values["enabled"],
                        schedule_cron=values["schedule_cron"] or None,
                        storage_config_id=int(values["storage_config_id"]),
                        remote_path=values["remote_path"],
                        script_version_id=version_id,
                        backup_params_json=params_json,
                        retention_count=int(values["retention_count"] or "0"),
                    )
                svc.scheduler.sync_task(task_id)
                flash("任务已创建", "success")
                return redirect(url_for("tasks.detail_view", task_id=task_id))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"创建任务失败：{exc}")

        for error in errors:
            flash(error, "error")

    return render_template(
        "task_form.html",
        mode="create",
        task_type=task_type,
        values=values,
        storages=storages,
        version_options=version_options,
        errors=errors,
        task=None,
        param_values={},
    )


@bp.route("/<int:task_id>")
def detail_view(task_id: int):
    svc = services()
    task = svc.ctx.tasks.get_task(task_id)
    if task is None:
        flash("任务不存在", "error")
        return redirect(url_for("tasks.list_view"))

    runs_total = svc.ctx.runs.count_runs(task_id=task_id)
    rpage, runs_total_pages, runs_offset = paginate(
        runs_total, parse_page(request.args.get("rpage"))
    )
    runs = svc.ctx.runs.list_runs(task_id=task_id, limit=PAGE_SIZE, offset=runs_offset)

    backups: list[dict] = []
    backups_total = 0
    bpage = 1
    backups_total_pages = 1
    version = None
    has_restore_entry = False
    if task["task_type"] == "software":
        backups_total = svc.ctx.backups.count_by_task(task_id)
        bpage, backups_total_pages, b_offset = paginate(
            backups_total, parse_page(request.args.get("bpage"))
        )
        backups = svc.ctx.backups.list_by_task(task_id, limit=PAGE_SIZE, offset=b_offset)
        has_restore_entry = svc.ctx.backups.has_restorable(task_id)
        if task["script_version_id"]:
            version = svc.scripts.get_version(task["script_version_id"])
    restorable_backup_ids = {
        backup["id"] for backup in backups if supports_restore(json.loads(backup["schema_snapshot"]))
    }
    return render_template(
        "task_detail.html",
        task=task,
        runs=runs,
        runs_total=runs_total,
        rpage=rpage,
        runs_total_pages=runs_total_pages,
        backups=backups,
        backups_total=backups_total,
        bpage=bpage,
        backups_total_pages=backups_total_pages,
        restorable_backup_ids=restorable_backup_ids,
        has_restore_entry=has_restore_entry,
        version=version,
        params=json.loads(task["backup_params_json"] or "{}") if task["task_type"] == "software" else {},
    )


@bp.route("/<int:task_id>/edit", methods=["GET", "POST"])
def edit_view(task_id: int):
    svc = services()
    task = svc.ctx.tasks.get_task(task_id)
    if task is None:
        flash("任务不存在", "error")
        return redirect(url_for("tasks.list_view"))

    task_type = task["task_type"]
    storages = svc.ctx.storages.list_all()
    version_options = _version_options(svc)
    errors: list[str] = []

    values = {
        "enabled": bool(task["enabled"]),
        "name": task["name"],
        "schedule_cron": task["schedule_cron"] or "",
        "storage_config_id": str(task["storage_config_id"]),
        "remote_path": task["remote_path"],
    }
    if task_type == "directory":
        values.update(
            {
                "source_dir": task["source_dir"],
                "use_gitignore": bool(task["use_gitignore"]),
                "include_patterns": task["include_patterns"] or "",
                "exclude_patterns": task["exclude_patterns"] or "",
            }
        )
    else:
        values.update(
            {
                "script_version_id": str(task["script_version_id"]),
                "retention_count": str(task["retention_count"]),
            }
        )

    if request.method == "POST":
        values = _collect_values(task_type)
        errors = _validate_common(values, storages)
        params_json = task["backup_params_json"] if task_type == "software" else "{}"
        version_id = task["script_version_id"] if task_type == "software" else None

        if task_type == "directory":
            errors += _validate_directory(values)
        else:
            errors += _validate_retention(values)
            try:
                params = _software_params(svc, values, version_options)
                params_json = json.dumps(params, ensure_ascii=False)
                version_id = int(values["script_version_id"])
            except (SchemaError, ValueError) as exc:
                errors.append(str(exc))

        if not errors:
            try:
                svc.ctx.tasks.update_common(
                    task_id,
                    name=values["name"],
                    enabled=values["enabled"],
                    schedule_cron=values["schedule_cron"] or None,
                    storage_config_id=int(values["storage_config_id"]),
                    remote_path=values["remote_path"],
                )
                if task_type == "directory":
                    svc.ctx.tasks.update_directory_config(
                        task_id,
                        source_dir=values["source_dir"],
                        use_gitignore=values["use_gitignore"],
                        include_patterns=values["include_patterns"],
                        exclude_patterns=values["exclude_patterns"],
                    )
                else:
                    svc.ctx.tasks.update_software_config(
                        task_id,
                        script_version_id=version_id,
                        backup_params_json=params_json,
                        retention_count=int(values["retention_count"] or "0"),
                    )
                svc.scheduler.sync_task(task_id)
                flash("任务已更新", "success")
                return redirect(url_for("tasks.detail_view", task_id=task_id))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"更新任务失败：{exc}")

        for error in errors:
            flash(error, "error")

    return render_template(
        "task_form.html",
        mode="edit",
        task_type=task_type,
        values=values,
        storages=storages,
        version_options=version_options,
        errors=errors,
        task=task,
        param_values=json.loads(task["backup_params_json"] or "{}")
        if task_type == "software"
        else {},
    )


@bp.route("/<int:task_id>/run", methods=["POST"])
def run_view(task_id: int):
    svc = services()
    try:
        run_id = svc.executor.trigger_backup(task_id, trigger_type="manual")
        flash("任务已开始执行", "success")
        return redirect(url_for("runs.detail_view", run_id=run_id))
    except BusyError as exc:
        flash(str(exc), "error")
    except Exception as exc:  # noqa: BLE001
        flash(f"触发执行失败：{exc}", "error")
    return redirect(url_for("tasks.detail_view", task_id=task_id))


@bp.route("/<int:task_id>/toggle", methods=["POST"])
def toggle_view(task_id: int):
    svc = services()
    task = svc.ctx.tasks.get_task(task_id)
    if task is None:
        flash("任务不存在", "error")
        return redirect(url_for("tasks.list_view"))
    new_state = not bool(task["enabled"])
    svc.ctx.tasks.set_enabled(task_id, new_state)
    svc.scheduler.sync_task(task_id)
    flash("任务已启用" if new_state else "任务已停用", "success")
    return redirect(request.referrer or url_for("tasks.list_view"))


@bp.route("/<int:task_id>/delete", methods=["POST"])
def delete_view(task_id: int):
    svc = services()
    if svc.executor.is_running(task_id):
        flash("任务正在执行中，无法删除", "error")
        return redirect(url_for("tasks.detail_view", task_id=task_id))
    svc.ctx.tasks.delete_task(task_id)
    svc.scheduler.remove_task(task_id)
    flash("任务已删除", "success")
    return redirect(url_for("tasks.list_view"))
