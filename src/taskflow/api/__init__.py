"""接口层：HTTP 传输适配。

包含三个部件：
- :mod:`taskflow.api.router`：与框架无关的路由表与请求/响应对象；
- :mod:`taskflow.api.handlers`：把服务层能力映射为 REST 端点；
- :mod:`taskflow.api.http_server`：基于标准库的 HTTP 服务器。

路由与服务器分离的好处：handler 可以不经网络直接被测试。
"""

from __future__ import annotations

__all__ = ["router", "handlers", "http_server"]
