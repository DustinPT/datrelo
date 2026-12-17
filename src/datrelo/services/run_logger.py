"""执行日志记录器。

将执行过程日志写入数据目录下的日志文件，并在写入时对敏感信息做脱敏，
超出大小上限后停止追加并提示截断。
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

# 常见敏感字段名，命中时对值做脱敏
_SENSITIVE_KEYS = (
    "secret_key",
    "secretkey",
    "secretaccesskey",
    "access_key",
    "accesskey",
    "password",
    "token",
)
_SENSITIVE_PATTERN = re.compile(
    r"(?i)(" + "|".join(_SENSITIVE_KEYS) + r")\s*[\"']?\s*[:=]\s*[\"']?([^\s\"',}]+)"
)


def sanitize(text: str) -> str:
    """对文本中的敏感信息进行脱敏。"""
    return _SENSITIVE_PATTERN.sub(lambda m: f"{m.group(1)}=***", text)


class RunLogger:
    """面向单次执行的日志记录器。"""

    def __init__(self, log_path: Path, max_bytes: int) -> None:
        self.log_path = log_path
        self.max_bytes = max_bytes
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.log_path.open("a", encoding="utf-8")
        self._size = 0
        self._truncated = False

    def log(self, message: str) -> None:
        """写入一行日志（自动附带时间戳并脱敏）。"""
        if self._truncated:
            return
        timestamp = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{timestamp}] {sanitize(message)}\n"
        data = line.encode("utf-8")
        if self._size + len(data) > self.max_bytes:
            self._fh.write("[日志超过大小上限，已截断]\n")
            self._fh.flush()
            self._truncated = True
            return
        self._size += len(data)
        self._fh.write(line)
        self._fh.flush()

    def close(self) -> None:
        try:
            self._fh.close()
        except Exception:
            pass
