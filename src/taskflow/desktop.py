"""桌面启动器：双击 exe 时启动本地服务并自动打开浏览器。

数据默认保存在 ``%APPDATA%\\TaskFlow``（非 Windows 为 ``~/.taskflow``），
因此 exe 可任意拷贝、双击即用，删除即卸载，不污染程序目录。

命令行用法（exe 与 ``python -m taskflow.desktop`` 一致）::

    TaskFlow.exe                  # 双击等价：起服务 + 打开浏览器
    TaskFlow.exe --port 9000      # 指定端口（被占用时自动改用随机端口）
    TaskFlow.exe --no-browser     # 只起服务，不弹浏览器
    TaskFlow.exe --data-dir D:\\data
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import webbrowser
from pathlib import Path

from .api.http_server import create_server
from .config import Config
from .container import Container

__all__ = ["main", "default_data_dir"]

logger = logging.getLogger("taskflow.desktop")


def default_data_dir() -> Path:
    """返回用户级数据目录（Windows 用 APPDATA，其他平台用 ~/.taskflow）。"""
    appdata = os.environ.get("APPDATA")
    path = Path(appdata) / "TaskFlow" if appdata else Path.home() / ".taskflow"
    path.mkdir(parents=True, exist_ok=True)
    return path


def main(argv: list[str] | None = None) -> int:
    """启动本地服务并阻塞，直到用户按 ``Ctrl+C``。"""
    parser = argparse.ArgumentParser(
        prog="TaskFlow",
        description="TaskFlow 桌面版：本地服务 + 内置网页 UI",
    )
    parser.add_argument("--port", type=int, default=8080, help="监听端口，默认 8080；被占用时自动换端口")
    parser.add_argument("--data-dir", default="", help="数据目录，默认 %%APPDATA%%\\TaskFlow")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")

    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    config = Config(storage="json", host="127.0.0.1", port=args.port, data_dir=str(data_dir))
    config.validate()

    container = Container.build(config)
    try:
        server = create_server(container)
    except OSError:
        logger.warning("端口 %s 被占用，改用系统分配的端口", args.port)
        server = create_server(container, port=0)

    host, port = server.server_address[:2]
    url = f"http://{host}:{port}/"
    print("")
    print("  TaskFlow 已启动")
    print(f"  地址: {url}")
    print(f"  数据: {data_dir}")
    print("  关闭: 按 Ctrl+C 结束")
    print("")

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭…")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
