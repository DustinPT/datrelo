"""管理账号登录认证。

登录凭据来自数据目录下 ``config.toml`` 中的单一管理员账号，密码以哈希形式校验。
登录态保存在 Flask 会话中，采用浏览器会话型 Cookie，浏览器关闭后失效。
"""

from __future__ import annotations

from urllib.parse import urlsplit

from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

bp = Blueprint("auth", __name__)

# 会话中记录管理员登录态，使用明确前缀避免与未来多用户体系冲突
SESSION_AUTH_KEY = "admin_authenticated"
SESSION_USERNAME_KEY = "admin_username"


def _admin_account():
    """获取配置文件中已校验通过的管理员账号。"""
    return current_app.extensions["datrelo"].ctx.config.app_config.admin


def is_authenticated() -> bool:
    """当前请求是否已登录。"""
    return session.get(SESSION_AUTH_KEY) is True


def current_username() -> str | None:
    """当前登录的管理员用户名，未登录时返回 ``None``。"""
    if not is_authenticated():
        return None
    return session.get(SESSION_USERNAME_KEY)


def _safe_next(target: str | None) -> str:
    """校验登录后的回跳地址，仅允许站内相对路径，避免开放重定向。"""
    fallback = url_for("dashboard.index")
    if not target or not target.startswith("/") or target.startswith("//"):
        return fallback
    if urlsplit(target).netloc:
        return fallback
    return target


@bp.route("/login", methods=["GET", "POST"])
def login():
    """展示登录页并处理登录提交。"""
    if is_authenticated():
        return redirect(url_for("dashboard.index"))

    next_target = request.values.get("next")
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        account = _admin_account()
        if username == account.username and check_password_hash(account.password_hash, password):
            session.clear()
            session[SESSION_AUTH_KEY] = True
            session[SESSION_USERNAME_KEY] = account.username
            return redirect(_safe_next(next_target))
        # 统一提示，不区分“用户名不存在”与“密码错误”
        flash("用户名或密码错误", "error")

    return render_template("login.html", next=next_target or "")


@bp.route("/logout", methods=["POST"])
def logout():
    """退出登录并清理会话。"""
    session.clear()
    flash("已退出登录", "success")
    return redirect(url_for("auth.login"))
