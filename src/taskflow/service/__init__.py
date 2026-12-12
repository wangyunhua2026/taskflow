"""服务层：跨实体的业务规则编排。

服务层是唯一可以同时访问多个仓储的地方，承担：
参数校验、实体存在性校验、状态机判定、事务性编排（如删任务连带删评论）。

服务层不感知 HTTP / CLI，也不直接抛 ``ValueError``（统一转为 :class:`AppError` 子类），
这样上层只需处理一种异常体系。
"""

from __future__ import annotations

__all__ = ["TaskService", "UserService", "StatsService"]
