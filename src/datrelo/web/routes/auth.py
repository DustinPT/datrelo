"""管理账号登录认证。

登录凭据来自数据目录下 ``config.toml`` 中的单一管理员账号，密码以哈希形式校验。
登录态保存在 Flask 会话中，采用浏览器会话型 Cookie，浏览器关闭后失效。

该模块还维护一个进程内全局登录限速器：连续失败次数超过阈值后，后续登录会进入冷却期。
这是一个面向个人使用场景的轻量策略，不区分来源 IP，也不持久化到数据库。
"""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from time import monotonic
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
THROTTLE_MAX_FAILURES = 5
THROTTLE_BASE_COOLDOWN_SECONDS = 5
THROTTLE_MAX_COOLDOWN_SECONDS = 300


@dataclass
class LoginThrottleState:
    """进程内全局登录限速状态。"""

    failures: int = 0
    blocked_until: float = 0.0


_throttle_lock = Lock()
_throttle_state = LoginThrottleState()


def _admin_account():
    """获取配置文件中已校验通过的管理员账号。"""
    return current_app.extensions["datrelo"].ctx.config.app_config.admin


def reset_login_throttle() -> None:
    """重置进程内全局登录限速状态。"""
    with _throttle_lock:
        _throttle_state.failures = 0
        _throttle_state.blocked_until = 0.0


def _remaining_cooldown_seconds() -> int:
    """返回当前剩余冷却秒数；未冷却时返回 ``0``。"""
    with _throttle_lock:
        remaining = _throttle_state.blocked_until - monotonic()
    return max(0, int(remaining + 0.999))


def _register_failed_login() -> None:
    """记录一次失败登录，并在超过阈值后进入冷却。"""
    with _throttle_lock:
        _throttle_state.failures += 1
        if _throttle_state.failures < THROTTLE_MAX_FAILURES:
            return
        level = min(_throttle_state.failures - THROTTLE_MAX_FAILURES, 5)
        cooldown = min(
            THROTTLE_MAX_COOLDOWN_SECONDS,
            THROTTLE_BASE_COOLDOWN_SECONDS * (2**level),
        )
        _throttle_state.blocked_until = max(_throttle_state.blocked_until, monotonic()) + cooldown


def _clear_failed_logins() -> None:
    """登录成功后清空全局失败计数和冷却状态。"""
    with _throttle_lock:
        _throttle_state.failures = 0
        _throttle_state.blocked_until = 0.0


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
        remaining = _remaining_cooldown_seconds()
        if remaining > 0:
            flash(f"登录失败次数过多，请在 {remaining} 秒后重试", "error")
            return render_template("login.html", next=next_target or ""), 429

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        account = _admin_account()
        if username == account.username and check_password_hash(account.password_hash, password):
            _clear_failed_logins()
            session.clear()
            session[SESSION_AUTH_KEY] = True
            session[SESSION_USERNAME_KEY] = account.username
            return redirect(_safe_next(next_target))
        # 统一提示，不区分“用户名不存在”与“密码错误”
        _register_failed_login()
        flash("用户名或密码错误", "error")

    return render_template("login.html", next=next_target or "")


@bp.route("/logout", methods=["POST"])
def logout():
    """退出登录并清理会话。"""
    session.clear()
    flash("已退出登录", "success")
    return redirect(url_for("auth.login"))
