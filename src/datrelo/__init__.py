"""Datrelo：个人数据备份与恢复管理工具。

该包提供一个轻量级的单体 Web 应用，统一管理目录镜像备份和
基于 Python 脚本的软件数据备份，并将数据保存到 S3 兼容存储。
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("datrelo")
except PackageNotFoundError:  # 源码未安装为包时（例如以 PYTHONPATH 直接运行），回退到占位版本
    __version__ = "0.0.0"
