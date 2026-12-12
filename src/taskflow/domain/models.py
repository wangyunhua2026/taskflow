"""领域模型：``User`` / ``Task`` / ``Comment``。

模型只承载数据与「自身可判定」的小逻辑（是否逾期、序列化、不可变更新），
不持有仓储引用、不做跨实体校验——跨实体规则属于服务层职责。

所有模型都是可序列化的 dataclass，``to_dict`` / ``from_dict`` 构成
内存对象与 JSON 快照之间的唯一转换边界。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from ..utils.timeutil import ensure_aware, from_iso, to_iso, utcnow
from .enums import Priority, Role, TaskStatus

__all__ = ["User", "Task", "Comment"]


@dataclass
class User:
    """系统用户。当前版本用于任务的指派人（assignee）与评论作者。"""

    id: str
    name: str
    email: str
    role: Role = Role.MEMBER
    created_at: datetime = field(default_factory=utcnow)

    def to_dict(self) -> dict[str, Any]:
        """序列化为可 JSON 化的字典。"""
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "role": self.role.value,
            "created_at": to_iso(self.created_at),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "User":
        """从快照字典还原对象。"""
        return cls(
            id=data["id"],
            name=data["name"],
            email=data["email"],
            role=Role.parse(data.get("role", Role.MEMBER)),
            created_at=from_iso(data.get("created_at")) or utcnow(),
        )


@dataclass
class Task:
    """任务（工单）实体，是系统的核心聚合根。"""

    id: str
    title: str
    description: str = ""
    status: TaskStatus = TaskStatus.BACKLOG
    priority: Priority = Priority.NORMAL
    assignee_id: str | None = None
    tags: list[str] = field(default_factory=list)
    due_at: datetime | None = None
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)
    completed_at: datetime | None = None

    # ------------------------------------------------------------------ 行为
    def is_overdue(self, now: datetime | None = None) -> bool:
        """是否已逾期：有截止时间、未进入终态、且当前时间超过截止时间。"""
        if self.due_at is None or self.status.is_terminal:
            return False
        return ensure_aware(self.due_at) < ensure_aware(now or utcnow())

    def lead_time(self) -> timedelta | None:
        """交付周期（创建 -> 完成）；未完成时返回 ``None``。"""
        if self.completed_at is None:
            return None
        return ensure_aware(self.completed_at) - ensure_aware(self.created_at)

    def evolve(self, **changes: Any) -> "Task":
        """返回应用了变更的新实例（不修改原对象）。

        未显式传入 ``updated_at`` 时自动刷新为当前时间。
        """
        payload: dict[str, Any] = dict(changes)
        payload.setdefault("updated_at", utcnow())
        return replace(self, **payload)

    # -------------------------------------------------------------- 序列化
    def to_dict(self) -> dict[str, Any]:
        """序列化为可 JSON 化的字典。"""
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "status": self.status.value,
            "priority": self.priority.value,
            "assignee_id": self.assignee_id,
            "tags": list(self.tags),
            "due_at": to_iso(self.due_at),
            "created_at": to_iso(self.created_at),
            "updated_at": to_iso(self.updated_at),
            "completed_at": to_iso(self.completed_at),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Task":
        """从快照字典还原对象（兼容旧快照缺字段的情况）。"""
        return cls(
            id=data["id"],
            title=data["title"],
            description=data.get("description", ""),
            status=TaskStatus.parse(data.get("status", TaskStatus.BACKLOG)),
            priority=Priority.parse(data.get("priority", Priority.NORMAL)),
            assignee_id=data.get("assignee_id"),
            tags=list(data.get("tags") or []),
            due_at=from_iso(data.get("due_at")),
            created_at=from_iso(data.get("created_at")) or utcnow(),
            updated_at=from_iso(data.get("updated_at")) or utcnow(),
            completed_at=from_iso(data.get("completed_at")),
        )


@dataclass
class Comment:
    """任务评论。"""

    id: str
    task_id: str
    author_id: str
    content: str
    created_at: datetime = field(default_factory=utcnow)

    def to_dict(self) -> dict[str, Any]:
        """序列化为可 JSON 化的字典。"""
        return {
            "id": self.id,
            "task_id": self.task_id,
            "author_id": self.author_id,
            "content": self.content,
            "created_at": to_iso(self.created_at),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Comment":
        """从快照字典还原对象。"""
        return cls(
            id=data["id"],
            task_id=data["task_id"],
            author_id=data["author_id"],
            content=data.get("content", ""),
            created_at=from_iso(data.get("created_at")) or utcnow(),
        )
