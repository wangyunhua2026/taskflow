"""领域枚举与状态机规则。

任务状态的合法流转集中定义在 :data:`ALLOWED_TRANSITIONS`，
服务层只调用 :func:`can_transition` 判定，避免把规则散落在各处。
"""

from __future__ import annotations

from enum import Enum
from typing import Any, TypeVar

__all__ = [
    "TaskStatus",
    "Priority",
    "Role",
    "ALLOWED_TRANSITIONS",
    "can_transition",
]

_E = TypeVar("_E", bound=Enum)


def _parse_enum(enum_cls: type[_E], value: Any) -> _E:
    """把字符串/枚举统一转换为枚举成员，失败时抛出带中文提示的 ``ValueError``。"""
    if isinstance(value, enum_cls):
        return value
    try:
        return enum_cls(str(value).strip().lower())
    except (ValueError, AttributeError) as exc:
        allowed = ", ".join(member.value for member in enum_cls)
        raise ValueError(f"未知的 {enum_cls.__name__}: {value!r}（可选值：{allowed}）") from exc


class TaskStatus(str, Enum):
    """任务状态。"""

    BACKLOG = "backlog"          # 需求池
    TODO = "todo"                # 待开始
    IN_PROGRESS = "in_progress"  # 进行中
    REVIEW = "review"            # 待验收
    DONE = "done"                # 已完成
    CANCELLED = "cancelled"      # 已取消

    @property
    def is_terminal(self) -> bool:
        """是否终态（已完成/已取消），终态不计入「未完成」统计。"""
        return self in (TaskStatus.DONE, TaskStatus.CANCELLED)

    @classmethod
    def parse(cls, value: Any) -> "TaskStatus":
        """宽松解析：接受枚举成员或任意大小写字符串。"""
        return _parse_enum(cls, value)


#: 状态机：源状态 -> 允许迁移到的目标状态集合
ALLOWED_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.BACKLOG: frozenset({TaskStatus.TODO, TaskStatus.CANCELLED}),
    TaskStatus.TODO: frozenset({TaskStatus.IN_PROGRESS, TaskStatus.BACKLOG, TaskStatus.CANCELLED}),
    TaskStatus.IN_PROGRESS: frozenset({TaskStatus.REVIEW, TaskStatus.TODO, TaskStatus.CANCELLED}),
    TaskStatus.REVIEW: frozenset({TaskStatus.DONE, TaskStatus.IN_PROGRESS, TaskStatus.CANCELLED}),
    TaskStatus.DONE: frozenset({TaskStatus.TODO}),
    TaskStatus.CANCELLED: frozenset({TaskStatus.TODO}),
}


def can_transition(source: TaskStatus, target: TaskStatus) -> bool:
    """判断状态流转是否合法。"""
    return target in ALLOWED_TRANSITIONS.get(source, frozenset())


class Priority(str, Enum):
    """优先级。``weight`` 用于排序与加权统计。"""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"

    @property
    def weight(self) -> int:
        """数值权重，越大越紧急。"""
        return _PRIORITY_WEIGHTS[self]

    @classmethod
    def parse(cls, value: Any) -> "Priority":
        """宽松解析：接受枚举成员或任意大小写字符串。"""
        return _parse_enum(cls, value)


_PRIORITY_WEIGHTS: dict[Priority, int] = {
    Priority.LOW: 1,
    Priority.NORMAL: 2,
    Priority.HIGH: 3,
    Priority.URGENT: 4,
}


class Role(str, Enum):
    """用户角色。当前版本仅用于标识与统计，未做权限拦截。"""

    ADMIN = "admin"
    MEMBER = "member"

    @classmethod
    def parse(cls, value: Any) -> "Role":
        """宽松解析：接受枚举成员或任意大小写字符串。"""
        return _parse_enum(cls, value)
