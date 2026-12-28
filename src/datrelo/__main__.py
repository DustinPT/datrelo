"""命令行入口。"""

from __future__ import annotations

import argparse
import logging

from . import __version__
from .app import create_app
from .config import AppConfigError, Config

logger = logging.getLogger("datrelo")


def main() -> None:
    """启动 Datrelo Web 服务。"""
    parser = argparse.ArgumentParser(description="Datrelo 个人数据备份与恢复工具")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址")
    parser.add_argument("--port", type=int, default=8765, help="监听端口")
    parser.add_argument("--data-dir", default=None, help="数据目录（默认 ./data）")
    parser.add_argument("--debug", action="store_true", help="开启调试模式")
    parser.add_argument("--no-scheduler", action="store_true", help="不启动定时调度器")
    parser.add_argument("--version", action="version", version=f"datrelo {__version__}")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logger.info("Datrelo v%s 启动中，监听 %s:%d", __version__, args.host, args.port)

    try:
        config = Config(args.data_dir)
    except AppConfigError as exc:
        logger.error("启动失败：%s", exc)
        raise SystemExit(1) from exc
    app = create_app(config, enable_scheduler=not args.no_scheduler)
    app.run(host=args.host, port=args.port, debug=args.debug, use_reloader=False)


if __name__ == "__main__":
    main()
