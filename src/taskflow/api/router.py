"""与框架无关的极简路由器。

支持能力：
- 路径参数：``/api/tasks/{task_id}``；
- 方法匹配与 405 区分；
- 统一异常 -> HTTP 响应映射（:class:`AppError` 自带状态码）。

由于 :meth:`Router.dispatch` 只依赖字符串与方法名，单元测试可以完全绕过 socket。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from ..domain.errors import AppError, NotFoundError, ValidationError

__all__ = ["Request", "Response", "Router", "MethodNotAllowedError", "Handler"]

#: handler 签名：接收 Request，返回响应体（自动包 200/201）或显式 Response
Handler = Callable[["Request"], Any]

_PARAM_PATTERN = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


class MethodNotAllowedError(AppError):
    """路径存在但方法不支持（405）。"""

    code = "method_not_allowed"
    http_status = 405
    default_message = "HTTP 方法不被允许"


@dataclass
class Request:
    """一次请求的不可变视图（由路由器构造）。"""

    method: str
    path: str
    path_params: dict[str, str] = field(default_factory=dict)
    query: dict[str, str] = field(default_factory=dict)
    body: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------ 取值辅助
    def param(self, name: str) -> str:
        """取路径参数，缺失视为路由错误。"""
        try:
            return self.path_params[name]
        except KeyError as exc:  # pragma: no cover - 路由已保证存在
            raise NotFoundError(f"缺少路径参数: {name}") from exc

    def query_int(self, name: str, default: int = 0) -> int:
        """取整数查询参数，非法值抛 :class:`ValidationError`。"""
        raw = self.query.get(name)
        if raw is None or raw == "":
            return default
        try:
            return int(raw)
        except ValueError as exc:
            raise ValidationError(f"参数 {name} 必须是整数", field=name) from exc

    def query_bool(self, name: str, default: bool = False) -> bool:
        """取布尔查询参数（``1/true/yes/on`` 视为真）。"""
        raw = self.query.get(name)
        if raw is None or raw == "":
            return default
        return raw.strip().lower() in {"1", "true", "yes", "on"}

    def query_list(self, name: str) -> list[str] | None:
        """取逗号分隔的列表参数，缺省返回 ``None``（表示不过滤）。"""
        raw = self.query.get(name)
        if not raw:
            return None
        return [part.strip() for part in raw.split(",") if part.strip()]

    def require(self, *names: str) -> None:
        """断言请求体中存在非空字段。"""
        missing = [name for name in names if self.body.get(name) in (None, "")]
        if missing:
            raise ValidationError(f"缺少必填字段: {', '.join(missing)}", fields=missing)


@dataclass
class Response:
    """一次响应。``body`` 会在传输层被 JSON 序列化（``None`` 表示无正文）。"""

    status: int = 200
    body: Any = None
    headers: dict[str, str] = field(default_factory=dict)


class Router:
    """路由表：注册、匹配与派发。"""

    def __init__(self) -> None:
        self._routes: list[tuple[str, re.Pattern[str], tuple[str, ...], Handler]] = []

    # ---------------------------------------------------------------- 注册
    def add(self, method: str, path: str, handler: Handler) -> Handler:
        """注册一条路由。

        Args:
            method: HTTP 方法（大小写不敏感）。
            path: 路由模板，如 ``/api/tasks/{task_id}``。
            handler: 处理函数。

        Returns:
            原样返回 ``handler``，便于装饰器式使用。
        """
        self._routes.append(
            (method.upper(), _compile(path), _extract_params(path), handler)
        )
        return handler

    def route(self, method: str, path: str) -> Callable[[Handler], Handler]:
        """装饰器写法：``@router.route("GET", "/health")``。"""

        def decorator(handler: Handler) -> Handler:
            self.add(method, path, handler)
            return handler

        return decorator

    def get(self, path: str) -> Callable[[Handler], Handler]:
        """注册 GET 路由。"""
        return self.route("GET", path)

    def post(self, path: str) -> Callable[[Handler], Handler]:
        """注册 POST 路由。"""
        return self.route("POST", path)

    def patch(self, path: str) -> Callable[[Handler], Handler]:
        """注册 PATCH 路由。"""
        return self.route("PATCH", path)

    def delete(self, path: str) -> Callable[[Handler], Handler]:
        """注册 DELETE 路由。"""
        return self.route("DELETE", path)

    # ---------------------------------------------------------------- 匹配
    def match(self, method: str, path: str) -> tuple[Handler, dict[str, str]]:
        """匹配路由。

        Returns:
            ``(handler, path_params)``。

        Raises:
            MethodNotAllowedError: 路径匹配但方法不支持。
            NotFoundError: 没有任何路由匹配。
        """
        method = method.upper()
        allowed: set[str] = set()
        for route_method, pattern, names, handler in self._routes:
            matched = pattern.match(path)
            if not matched:
                continue
            if route_method != method:
                allowed.add(route_method)
                continue
            return handler, dict(zip(names, matched.groups()))
        if allowed:
            raise MethodNotAllowedError(
                f"方法 {method} 不被支持", path=path, allowed=sorted(allowed)
            )
        raise NotFoundError(f"未找到路由: {method} {path}", path=path)

    def dispatch(
        self,
        method: str,
        path: str,
        query: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> Response:
        """执行一次请求并返回响应（异常统一转换为错误响应，不向外抛）。"""
        try:
            handler, params = self.match(method, path)
            request = Request(
                method=method.upper(),
                path=path,
                path_params=params,
                query=dict(query or {}),
                body=dict(body or {}),
            )
            result = handler(request)
            if isinstance(result, Response):
                return result
            # 默认 200；需要 201 的「创建」类端点由 handler 显式返回 Response
            return Response(status=200, body=result)
        except AppError as exc:
            return Response(status=exc.http_status, body={"error": exc.to_dict()})
        except ValueError as exc:
            # 枚举解析等底层 ValueError 兜底为 400，避免泄漏 500
            return Response(
                status=400,
                body={"error": {"code": "validation_error", "message": str(exc)}},
            )

    @property
    def routes(self) -> list[tuple[str, str]]:
        """返回 ``[(method, 编译后的正则表达式)]``，用于自检与文档生成。"""
        return [(method, pattern.pattern) for method, pattern, _, _ in self._routes]


def _extract_params(path: str) -> tuple[str, ...]:
    """提取路由模板中的参数名，顺序与匹配组一致。"""
    return tuple(_PARAM_PATTERN.findall(path))


def _compile(path: str) -> re.Pattern[str]:
    """把路由模板编译为正则：``{name}`` -> 命名捕获组 ``[^/]+``。"""
    parts: list[str] = []
    cursor = 0
    for matched in _PARAM_PATTERN.finditer(path):
        parts.append(re.escape(path[cursor:matched.start()]))
        parts.append(f"(?P<{matched.group(1)}>[^/]+)")
        cursor = matched.end()
    parts.append(re.escape(path[cursor:]))
    return re.compile("^" + "".join(parts) + "/?$")
