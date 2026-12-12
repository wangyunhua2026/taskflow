"""依赖装配（轻量级容器）。

项目不引入任何 DI 框架，而是在这里显式完成三件事：

1. 依据 ``Config.storage`` 选择仓储实现（内存 / JSON 文件）；
2. 把仓储注入服务层；
3. 把服务层聚合进 :class:`Container`，供 HTTP 层与 CLI 层复用。

这样「选择实现」只发生在一处，测试时可以传入内存仓储而不触碰磁盘。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import Config
from .domain.models import Comment, Task, User
from .repository.base import InMemoryRepository
from .repository.json_file import (
    JsonCommentRepository,
    JsonTaskRepository,
    JsonUserRepository,
)
from .repository.memory import (
    MemoryCommentRepository,
    MemoryTaskRepository,
    MemoryUserRepository,
)
from .service.stats_service import StatsService
from .service.task_service import TaskService
from .service.user_service import UserService

__all__ = ["Container"]


@dataclass
class Container:
    """应用对象图：配置 + 仓储 + 服务。"""

    config: Config
    task_repository: InMemoryRepository[Task]
    user_repository: InMemoryRepository[User]
    comment_repository: InMemoryRepository[Comment]
    task_service: TaskService
    user_service: UserService
    stats_service: StatsService

    @classmethod
    def build(cls, config: Config) -> "Container":
        """根据配置构建完整对象图。

        Args:
            config: 已校验的配置。

        Returns:
            可直接提供给 HTTP 层或 CLI 层的容器。
        """
        tasks, users, comments = _build_repositories(config)
        task_service = TaskService(tasks, users, comments)
        user_service = UserService(users)
        stats_service = StatsService(tasks, users)
        return cls(
            config=config,
            task_repository=tasks,
            user_repository=users,
            comment_repository=comments,
            task_service=task_service,
            user_service=user_service,
            stats_service=stats_service,
        )


def _build_repositories(
    config: Config,
) -> tuple[
    InMemoryRepository[Task],
    InMemoryRepository[User],
    InMemoryRepository[Comment],
]:
    """按配置装配三个仓储实例。"""
    if config.storage == "memory":
        return MemoryTaskRepository(), MemoryUserRepository(), MemoryCommentRepository()

    data_dir = Path(config.data_dir)
    return (
        JsonTaskRepository(data_dir / "tasks.json"),
        JsonUserRepository(data_dir / "users.json"),
        JsonCommentRepository(data_dir / "comments.json"),
    )
