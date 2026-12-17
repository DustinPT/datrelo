"""存储管理页面。"""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ..helpers import services

bp = Blueprint("storage", __name__, url_prefix="/storage")


def _form_values() -> dict:
    return {
        "name": (request.form.get("name") or "").strip(),
        "endpoint": (request.form.get("endpoint") or "").strip(),
        "region": (request.form.get("region") or "").strip(),
        "bucket": (request.form.get("bucket") or "").strip(),
        "access_key": (request.form.get("access_key") or "").strip(),
        "secret_key": (request.form.get("secret_key") or "").strip(),
    }


def _validate(values: dict, *, require_secret: bool) -> list[str]:
    errors: list[str] = []
    if not values["name"]:
        errors.append("名称不能为空")
    if not values["bucket"]:
        errors.append("Bucket 不能为空")
    if not values["access_key"]:
        errors.append("Access Key 不能为空")
    if require_secret and not values["secret_key"]:
        errors.append("Secret Key 不能为空")
    return errors


@bp.route("/")
def list_view():
    svc = services()
    configs = [svc.storage.mask(config) for config in svc.storage.list_configs()]
    return render_template("storage_list.html", configs=configs)


@bp.route("/new", methods=["GET", "POST"])
def create_view():
    svc = services()
    values = {"name": "", "endpoint": "", "region": "", "bucket": "", "access_key": "", "secret_key": ""}
    if request.method == "POST":
        values = _form_values()
        errors = _validate(values, require_secret=True)
        action = request.form.get("action", "save")
        if not errors and action == "test":
            try:
                svc.storage.test_values(values)
                flash("连接测试成功", "success")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"连接测试失败：{exc}")
        elif not errors and action == "save":
            try:
                svc.storage.create(values)
                flash("存储配置已保存", "success")
                return redirect(url_for("storage.list_view"))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"保存失败：{exc}")
        for error in errors:
            flash(error, "error")
        return render_template("storage_form.html", values=values, mode="create", errors=errors)
    return render_template("storage_form.html", values=values, mode="create", errors=[])


@bp.route("/<int:storage_id>/edit", methods=["GET", "POST"])
def edit_view(storage_id: int):
    svc = services()
    config = svc.storage.get_config(storage_id)
    if config is None:
        flash("存储配置不存在", "error")
        return redirect(url_for("storage.list_view"))

    values = {
        "id": storage_id,
        "name": config["name"],
        "endpoint": config["endpoint"] or "",
        "region": config["region"] or "",
        "bucket": config["bucket"],
        "access_key": config["access_key"],
        "secret_key": "",
    }
    if request.method == "POST":
        values = {**_form_values(), "id": storage_id}
        errors = _validate(values, require_secret=False)
        action = request.form.get("action", "save")
        if not errors and action == "test":
            try:
                svc.storage.test_values({**values, "storage_id": storage_id})
                flash("连接测试成功", "success")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"连接测试失败：{exc}")
        elif not errors and action == "save":
            try:
                svc.storage.update(storage_id, values)
                flash("存储配置已更新", "success")
                return redirect(url_for("storage.list_view"))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"保存失败：{exc}")
        for error in errors:
            flash(error, "error")
        return render_template("storage_form.html", values=values, mode="edit", errors=errors)

    return render_template("storage_form.html", values=values, mode="edit", errors=[])


@bp.route("/<int:storage_id>/test", methods=["POST"])
def test_view(storage_id: int):
    svc = services()
    try:
        svc.storage.test_saved(storage_id)
        flash("连接测试成功", "success")
    except Exception as exc:  # noqa: BLE001
        flash(f"连接测试失败：{exc}", "error")
    return redirect(url_for("storage.list_view"))


@bp.route("/<int:storage_id>/delete", methods=["POST"])
def delete_view(storage_id: int):
    svc = services()
    try:
        svc.storage.delete(storage_id)
        flash("存储配置已删除", "success")
    except Exception as exc:  # noqa: BLE001
        flash(f"删除失败：{exc}", "error")
    return redirect(url_for("storage.list_view"))
