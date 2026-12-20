"""脚本管理页面。"""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ...services import get_group_schema
from ..helpers import services

bp = Blueprint("scripts", __name__, url_prefix="/scripts")


@bp.route("/")
def list_view():
    svc = services()
    scripts = svc.scripts.list_scripts()
    return render_template("script_list.html", scripts=scripts)


@bp.route("/new", methods=["GET", "POST"])
def new_view():
    svc = services()
    values = {"name": "", "description": ""}
    if request.method == "POST":
        values = {
            "name": (request.form.get("name") or "").strip(),
            "description": (request.form.get("description") or "").strip(),
        }
        upload = request.files.get("file")
        errors: list[str] = []
        if not values["name"]:
            errors.append("脚本名称不能为空")
        if upload is None or not upload.filename:
            errors.append("请选择要上传的 Python 脚本文件")

        if not errors:
            try:
                version_id = svc.scripts.create_script(
                    name=values["name"],
                    description=values["description"],
                    filename=upload.filename,
                    data=upload.read(),
                )
                version = svc.scripts.get_version(version_id)
                flash("脚本上传成功，已通过 Schema 校验", "success")
                return redirect(url_for("scripts.detail_view", script_id=version["script_id"]))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"脚本注册失败：{exc}")

        for error in errors:
            flash(error, "error")
        return render_template("script_new.html", values=values, errors=errors)

    return render_template("script_new.html", values=values, errors=[])


@bp.route("/<int:script_id>")
def detail_view(script_id: int):
    svc = services()
    script = svc.scripts.get_script(script_id)
    if script is None:
        flash("脚本不存在", "error")
        return redirect(url_for("scripts.list_view"))

    versions = svc.scripts.list_versions(script_id)
    version_details = []
    for version in versions:
        schema = svc.scripts.parse_schema(version)
        restore_schema = get_group_schema(schema, "restore")
        version_details.append(
            {
                "version": version,
                "backup_fields": svc.scripts.form_fields(version, "backup"),
                "restore_fields": svc.scripts.form_fields(version, "restore"),
                "backup_schema": get_group_schema(schema, "backup", required=True),
                "restore_schema": restore_schema,
                "restore_supported": restore_schema is not None,
            }
        )
    return render_template(
        "script_detail.html",
        script=script,
        version_details=version_details,
    )


@bp.route("/<int:script_id>/versions", methods=["POST"])
def add_version_view(script_id: int):
    svc = services()
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        flash("请选择要上传的 Python 脚本文件", "error")
        return redirect(url_for("scripts.detail_view", script_id=script_id))
    try:
        svc.scripts.add_version(script_id, filename=upload.filename, data=upload.read())
        flash("新脚本版本已上传并通过 Schema 校验", "success")
    except Exception as exc:  # noqa: BLE001
        flash(f"上传新版本失败：{exc}", "error")
    return redirect(url_for("scripts.detail_view", script_id=script_id))


@bp.route("/<int:script_id>/delete", methods=["POST"])
def delete_view(script_id: int):
    svc = services()
    try:
        svc.scripts.delete_script(script_id)
        flash("脚本已删除", "success")
    except Exception as exc:  # noqa: BLE001
        flash(f"删除失败：{exc}", "error")
    return redirect(url_for("scripts.list_view"))
