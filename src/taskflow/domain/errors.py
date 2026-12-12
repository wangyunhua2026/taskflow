"""应用异常体系。

所有「可预期」的错误都继承 :class:`AppError`，并自带：
- ``code``：机器可读错误码（前端/调用方可据此分支处理）；
- ``http_status``：HTTP 层映射的状态码；
- ``details``：结构化上下文（字段名、非法值、允许值等）。

不可预期异常不在此列，交由进程级兜底（HTTP 500 / CLI 非零退出码）。
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "AppError",
    "ValidationError",
    "NotFoundError",
    "ConflictError",
    "InvalidTransitionError",
    "StorageError",
]


class AppError(Exception):
    """所有业务异常的基类。"""

    code = "internal_error"
    http_status = 500
    default_message = "服务内部错误"

    def __init__(self, message: str | None = None, **details: Any) -> None:
        """构造异常。

        Args:
            message: 面向人的错误描述，缺省使用类级默认文案。
            **details: 结构化上下文，会原样出现在响应体中。
        """
        self.message = message or type(self).default_message
        self.details: dict[str, Any] = dict(details)
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        """转换为响应体片段。"""
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload

    def __repr__(self) -> str:  # pragma: no cover - 仅用于调试输出
        return f"{type(self).__name__}(code={self.code!r}, message={self.message!r})"


class ValidationError(AppError):
    """入参校验失败（400）。"""

    code = "validation_error"
    http_status = 400
    default_message = "请求参数不合法"


class NotFoundError(AppError):
    """资源不存在（404）。"""

    code = "not_found"
    http_status = 404
    default_message = "资源不存在"


class ConflictError(AppError):
    """资源状态或唯一性冲突（409），例如主键重复、邮箱被占用。"""

    code = "conflict"
    http_status = 409
    default_message = "资源状态冲突"


class InvalidTransitionError(ConflictError):
    """非法的任务状态流转（409）。"""

    code = "invalid_transition"
    default_message = "非法的状态流转"


class StorageError(AppError):
    """持久化层不可用（503）。"""

    code = "storage_error"
    http_status = 503
    default_message = "持久化存储不可用"
