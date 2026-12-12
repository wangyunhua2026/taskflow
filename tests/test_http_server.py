"""HTTP 传输层测试。

与 `test_api.py`（直接调用 Router.dispatch，不碰网络）互补：
这里会真的起一个 `ThreadingHTTPServer`（端口 0 由系统分配），用 socket 发请求，
专门验证 `TaskFlowHandler` 这一层的行为：

1. 未显式实现的方法（PUT / TRACE）必须被兜底转交路由器，返回 **405** 而不是
   标准库 `BaseHTTPRequestHandler` 默认的 **501**；
2. 路径本身不存在时仍返回 404（说明兜底只改了「方法」语义，没有破坏路由匹配）；
3. HEAD 请求返回正确响应头，但**不返回正文**（符合 HTTP/1.1）。
"""

from __future__ import annotations

import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from taskflow.api.http_server import create_server
from taskflow.config import Config
from taskflow.container import Container


class HttpServerTest(unittest.TestCase):
    """通过真实 HTTP 请求验证传输层的协议行为。"""

    @classmethod
    def setUpClass(cls) -> None:
        # 端口 0 = 由系统分配空闲端口，避免与其他测试/服务冲突
        container = Container.build(Config(storage="memory", host="127.0.0.1", port=8080))
        cls.server = create_server(container, host="127.0.0.1", port=0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        host, port = cls.server.server_address[:2]
        cls.base_url = f"http://{host}:{port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    # ------------------------------------------------------------ 辅助方法
    def call(self, method: str, path: str, body: object | None = None):
        """发请求并返回 ``(状态码, 响应头, 响应体字节)``；4xx 不抛异常。"""
        data = None
        headers: dict[str, str] = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        request = Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, dict(response.headers), response.read()
        except HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def error_payload(self, body: bytes) -> dict:
        """解析错误响应体。"""
        return json.loads(body.decode("utf-8"))["error"]

    # ------------------------------------------------------- 405 兜底逻辑
    def test_put_is_routed_and_returns_405(self) -> None:
        """PUT 未被显式实现，但必须返回 405（而非标准库默认的 501）。"""
        status, headers, body = self.call("PUT", "/api/tasks")

        self.assertNotEqual(501, status, "未显式实现的方法不应落到 BaseHTTPRequestHandler 的 501")
        self.assertEqual(405, status)
        self.assertIn("application/json", headers.get("Content-Type", ""))

        error = self.error_payload(body)
        self.assertEqual("method_not_allowed", error["code"])
        self.assertEqual("/api/tasks", error["details"]["path"])
        # 允许的方法列表能让调用方自我纠正
        self.assertEqual(["GET", "POST"], error["details"]["allowed"])

    def test_trace_is_routed_and_returns_405(self) -> None:
        """任意未注册方法（TRACE）都应走同一条兜底路径。"""
        status, _, body = self.call("TRACE", "/api/tasks")
        self.assertEqual(405, status)
        self.assertEqual("method_not_allowed", self.error_payload(body)["code"])

    def test_put_on_unknown_path_returns_404(self) -> None:
        """兜底只改变「方法」语义，路径不匹配时仍应是 404 而不是 405。"""
        status, _, body = self.call("PUT", "/api/unknown")
        self.assertEqual(404, status)
        self.assertEqual("not_found", self.error_payload(body)["code"])

    # ---------------------------------------------------------- HEAD 语义
    def test_head_returns_headers_without_body(self) -> None:
        """HEAD 应返回与 GET 一致的 Content-Length，但正文为空。"""
        get_status, _, get_body = self.call("GET", "/health")
        head_status, head_headers, head_body = self.call("HEAD", "/health")

        self.assertEqual(get_status, head_status)
        self.assertEqual(200, head_status)
        self.assertEqual(b"", head_body)
        self.assertEqual(str(len(get_body)), head_headers.get("Content-Length"))

    # ------------------------------------------------------ 回归：正常方法
    def test_supported_methods_still_work(self) -> None:
        """兜底逻辑不能影响已显式实现的方法。"""
        status, _, body = self.call("GET", "/health")
        self.assertEqual(200, status)
        self.assertEqual("ok", json.loads(body.decode("utf-8"))["status"])

        created, _, created_body = self.call("POST", "/api/tasks", {"title": "回归任务"})
        self.assertEqual(201, created)
        task_id = json.loads(created_body.decode("utf-8"))["data"]["id"]

        deleted, _, _ = self.call("DELETE", f"/api/tasks/{task_id}")
        self.assertEqual(204, deleted)


    # ------------------------------------------------------ 内置网页 UI
    def test_root_serves_builtin_ui(self) -> None:
        """根路径返回内置单页 UI（桌面版双击后打开的就是它）。"""
        status, headers, body = self.call("GET", "/")
        self.assertEqual(200, status)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        html = body.decode("utf-8")
        self.assertIn("TaskFlow", html)
        self.assertIn("/api/tasks", html)

    def test_favicon_returns_204(self) -> None:
        """浏览器自动请求 favicon 时不应记录为 404。"""
        status, _, body = self.call("GET", "/favicon.ico")
        self.assertEqual(204, status)
        self.assertEqual(b"", body)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
