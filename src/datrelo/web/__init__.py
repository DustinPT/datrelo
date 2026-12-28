"""Web 路由注册。"""

from __future__ import annotations

from flask import Flask


def register_blueprints(app: Flask) -> None:
    """注册全部蓝图。"""
    from .routes import auth, dashboard, restore, runs, scripts, storage, tasks

    app.register_blueprint(auth.bp)
    app.register_blueprint(dashboard.bp)
    app.register_blueprint(storage.bp)
    app.register_blueprint(scripts.bp)
    app.register_blueprint(tasks.bp)
    app.register_blueprint(restore.bp)
    app.register_blueprint(runs.bp)
