"""内存仓储实现。

数据仅存在于进程内，进程退出即丢失。适用于：单元测试、本地演示、CI。
通过 ``Config.storage = "memory"`` 切换。
"""

from __future__ import annotations

from ..domain.models import Comment, Task, User
from .base import InMemoryRepository

__all__ = ["MemoryTaskRepository", "MemoryUserRepository", "MemoryCommentRepository"]


class MemoryTaskRepository(InMemoryRepository[Task]):
    """任务内存仓储。"""

    entity_name = "任务"

    def _key(self, item: Task) -> str:
        return item.id


class MemoryUserRepository(InMemoryRepository[User]):
    """用户内存仓储。"""

    entity_name = "用户"

    def _key(self, item: User) -> str:
        return item.id


class MemoryCommentRepository(InMemoryRepository[Comment]):
    """评论内存仓储。"""

    entity_name = "评论"

    def _key(self, item: Comment) -> str:
        return item.id
