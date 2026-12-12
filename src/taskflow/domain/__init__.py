"""领域层：模型、枚举、异常与状态规则。

领域层是整个系统的「内核」，不依赖仓储、服务、接口层，
也不依赖任何第三方库，因此可以被任意传输层（HTTP / CLI / 消息队列）复用。
"""

from __future__ import annotations

__all__ = ["enums", "models", "errors"]
