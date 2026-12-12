"""HTTP 传输层：把标准库 ``ThreadingHTTPServer`` 适配到 :class:`Router`。

这一层只做「协议相关」的四件事：
1. 解析 URL / 查询串 / JSON 请求体；
2. 调用路由派发；
3. 序列化响应并写出；
4. 记录访问日志。

业务逻辑一律不写在这里，便于将来替换为 ASGI/WSGI 实现。
"""

from __future__ import annotations

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from ..container import Container
from ..domain.errors import ValidationError
from .handlers import build_router
from .router import Response, Router
from .ui import INDEX_HTML

__all__ = ["create_server", "serve", "TaskFlowHandler"]

logger = logging.getLogger("taskflow.api")

#: 请求体上限（1MB），避免超大报文占满内存
MAX_BODY_BYTES = 1_000_000


class TaskFlowHandler(BaseHTTPRequestHandler):
    """把 HTTP 请求转成 :class:`Response` 的请求处理器。"""

    server_version = "TaskFlow/1.0"
    protocol_version = "HTTP/1.1"

    #: 由 :func:`create_server` 通过子类注入
    router: Router

    def do_GET(self) -> None:  # noqa: N802 - 标准库命名约定
        self._handle("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._handle("POST")

    def do_PATCH(self) -> None:  # noqa: N802
        self._handle("PATCH")

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle("DELETE")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._write(Response(status=204, headers={"Allow": "GET,POST,PATCH,DELETE,OPTIONS"}))

    def __getattr__(self, name: str):
        """兜底路由任意 HTTP 方法。

        ``BaseHTTPRequestHandler`` 只对存在 ``do_<METHOD>`` 的请求进行派发，
        缺失时直接返回 501。这里把未显式实现的方法（如 ``PUT``、``TRACE``）
        也交给路由器，从而得到语义正确的 405（或 404），而不是 501。
        """
        if name.startswith("do_"):
            method = name[3:]

            def dispatch() -> None:
                self._handle(method)

            return dispatch
        raise AttributeError(name)

    # ------------------------------------------------------------------ 内部
    def _handle(self, method: str) -> None:
        parsed = urlparse(self.path)
        # 同名查询参数取最后一个值，与大多数框架行为一致
        query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
        # HEAD 语义等价于 GET（仅不返回正文），因此按 GET 匹配路由
        routed_method = "GET" if method.upper() == "HEAD" else method

        # 内置页面：根路径直接返回单页 UI（桌面版 exe 双击后打开的就是它）
        if routed_method == "GET" and parsed.path in ("/", "/index.html"):
            self._write_html(INDEX_HTML)
            return
        if parsed.path == "/favicon.ico":
            self._write(Response(status=204))
            return

        try:
            body = self._read_body()
            response = self.router.dispatch(routed_method, parsed.path, query=query, body=body)
        except ValidationError as exc:
            response = Response(status=exc.http_status, body={"error": exc.to_dict()})
        except Exception as exc:  # pragma: no cover - 兜底，避免连接被直接断开
            logger.exception("未处理异常: %s %s", method, parsed.path)
            response = Response(
                status=500,
                body={"error": {"code": "internal_error", "message": "服务内部错误"}},
            )
        self._write(response)

    def _read_body(self) -> dict[str, Any]:
        """读取并解析 JSON 请求体；空体返回空字典。"""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise ValidationError("Content-Length 非法") from exc
        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise ValidationError("请求体过大", limit=MAX_BODY_BYTES)
        raw = self.rfile.read(length)
        if not raw.strip():
            return {}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationError("请求体必须是合法 JSON") from exc
        if not isinstance(payload, dict):
            raise ValidationError("请求体必须是 JSON 对象")
        return payload

    def _write(self, response: Response) -> None:
        """序列化并写出响应。"""
        if response.status == 204 or response.body is None:
            self.send_response(response.status)
            self.send_header("Content-Length", "0")
            for name, value in response.headers.items():
                self.send_header(name, value)
            self.end_headers()
            return

        payload = json.dumps(response.body, ensure_ascii=False).encode("utf-8")
        self.send_response(response.status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        for name, value in response.headers.items():
            self.send_header(name, value)
        self.end_headers()
        # HEAD 请求只返回响应头，正文必须省略，否则会破坏 HTTP/1.1 连接
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(payload)

    def _write_html(self, html: str) -> None:
        """输出 HTML 页面（内置 UI 不走 JSON 响应包装）。"""
        payload = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(payload)

    def log_message(self, fmt: str, *args: Any) -> None:
        """把访问日志接入统一 logger，而不是直接写 stderr。"""
        logger.info("%s - %s", self.address_string(), fmt % args)


def create_server(container: Container, *, host: str | None = None, port: int | None = None) -> ThreadingHTTPServer:
    """创建（但不启动）HTTP 服务器。

    Args:
        container: 已装配好的依赖容器。
        host: 覆盖监听地址，默认取 ``Config.host``。
        port: 覆盖监听端口，默认取 ``Config.port``；传 ``0`` 可让系统分配随机端口（便于测试）。

    Returns:
        已绑定端口的 :class:`ThreadingHTTPServer` 实例。
    """
    config = container.config
    router = build_router(container.task_service, container.user_service, container.stats_service)
    handler_class = type("BoundTaskFlowHandler", (TaskFlowHandler,), {"router": router})
    server = ThreadingHTTPServer(
        (host or config.host, config.port if port is None else port),
        handler_class,
    )
    server.daemon_threads = True
    return server


def serve(container: Container) -> None:
    """启动服务器并阻塞，直到收到 ``Ctrl+C``。"""
    server = create_server(container)
    host, port = server.server_address[:2]
    logger.info("TaskFlow 已启动: http://%s:%s", host, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("收到中断信号，正在关闭服务")
    finally:
        server.server_close()
