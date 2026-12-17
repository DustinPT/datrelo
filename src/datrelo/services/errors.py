"""执行相关异常定义。"""

from __future__ import annotations


class RunError(RuntimeError):
    """执行过程中的可归类错误。

    ``stage`` 用于区分失败阶段，便于在界面上区分
    配置校验失败、脚本执行失败、存储访问失败和文件同步失败。
    """

    def __init__(self, stage: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage
