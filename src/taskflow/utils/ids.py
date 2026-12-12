"""主键生成。

统一采用「前缀 + 12 位十六进制」格式（如 ``task_9f2c1ab34de5``），
既保证全局唯一，又能从日志中一眼看出实体类型。
"""

from __future__ import annotations

from uuid import uuid4

__all__ = ["new_id"]


def new_id(prefix: str) -> str:
    """生成带业务前缀的随机主键。

    Args:
        prefix: 实体前缀，如 ``task`` / ``usr`` / ``cmt``。

    Returns:
        形如 ``task_9f2c1ab34de5`` 的字符串主键。
    """
    return f"{prefix}_{uuid4().hex[:12]}"
