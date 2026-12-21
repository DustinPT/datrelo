"""执行记录页面。"""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, Response, flash, redirect, render_template, request, url_for

from ..helpers import read_log_lines, services

bp = Blueprint("runs", __name__, url_prefix="/runs")

_STATUS_FILTERS = {"all", "queued", "running", "success", "failed"}


@bp.route("/")
def list_view():
    svc = services()
    status = request.args.get("status", "all")
    if status not in _STATUS_FILTERS:
        status = "all"
    runs = svc.ctx.runs.list_runs(limit=200)
    if status != "all":
        runs = [run for run in runs if run["status"] == status]
    return render_template("run_list.html", runs=runs, status=status)


@bp.route("/<int:run_id>")
def detail_view(run_id: int):
    svc = services()
    run = svc.ctx.runs.get_run(run_id)
    if run is None:
        flash("执行记录不存在", "error")
        return redirect(url_for("runs.list_view"))
    files = svc.ctx.runs.list_files(run_id)
    log_lines = read_log_lines(run["log_path"], limit=800)
    return render_template("run_detail.html", run=run, files=files, log_lines=log_lines)


@bp.route("/<int:run_id>/log")
def log_view(run_id: int):
    svc = services()
    run = svc.ctx.runs.get_run(run_id)
    if run is None or not run["log_path"]:
        return Response("日志不存在", status=404, mimetype="text/plain; charset=utf-8")
    path = Path(run["log_path"])
    if not path.is_file():
        return Response("日志文件不存在", status=404, mimetype="text/plain; charset=utf-8")
    return Response(path.read_text(encoding="utf-8", errors="replace"), mimetype="text/plain; charset=utf-8")
