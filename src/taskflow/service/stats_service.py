"""统计服务：为看板/报表类需求提供只读聚合视图。

该服务不写任何数据，只做「内存聚合 + 计算」，因此不需要事务与并发控制。
数据规模增长后可在此替换为 SQL 聚合，接口保持不变。
"""

from __future__ import annotations

import statistics
from datetime import datetime
from typing import Any, Callable

from ..domain.enums import Priority, TaskStatus
from ..domain.models import Task, User
from ..repository.base import InMemoryRepository
from ..utils.timeutil import ensure_aware, to_iso, utcnow

__all__ = ["StatsService"]


class StatsService:
    """任务统计用例。"""

    def __init__(
        self,
        tasks: InMemoryRepository[Task],
        users: InMemoryRepository[User],
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        """注入任务仓储、用户仓储与时钟。"""
        self._tasks = tasks
        self._users = users
        self._clock = clock

    # ------------------------------------------------------------------ 概览
    def overview(self, now: datetime | None = None) -> dict[str, Any]:
        """全局概览指标。

        Args:
            now: 统计基准时刻，默认取当前时间（可通过注入固定时间做确定性测试）。

        Returns:
            含总量、按状态/优先级分布、逾期数、完成率、平均交付周期等字段的字典。
        """
        moment = ensure_aware(now or self._clock())
        tasks = self._tasks.all()
        total = len(tasks)

        by_status = {state.value: 0 for state in TaskStatus}
        by_priority = {level.value: 0 for level in Priority}
        for task in tasks:
            by_status[task.status.value] += 1
            by_priority[task.priority.value] += 1

        done = [task for task in tasks if task.status is TaskStatus.DONE]
        overdue = [task for task in tasks if task.is_overdue(moment)]
        lead_seconds = [
            (ensure_aware(task.completed_at) - ensure_aware(task.created_at)).total_seconds()
            for task in done
            if task.completed_at is not None
        ]

        return {
            "total": total,
            "open": sum(1 for task in tasks if not task.status.is_terminal),
            "by_status": by_status,
            "by_priority": by_priority,
            "overdue": len(overdue),
            "completion_rate": round(len(done) / total, 4) if total else 0.0,
            "avg_lead_time_hours": round(statistics.mean(lead_seconds) / 3600, 2) if lead_seconds else 0.0,
            "generated_at": to_iso(moment),
        }

    # -------------------------------------------------------------- 成员负载
    def workload(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """按成员统计未完成任务数与逾期数，负载降序。

        Returns:
            每项含 ``assignee_id`` / ``name`` / ``open_tasks`` / ``overdue_tasks``；
            若存在未指派任务，末尾会额外追加一条 ``assignee_id`` 为 ``None`` 的记录。
        """
        moment = ensure_aware(now or self._clock())
        open_tasks = [task for task in self._tasks.all() if not task.status.is_terminal]

        buckets: dict[str | None, dict[str, int]] = {}
        for task in open_tasks:
            bucket = buckets.setdefault(task.assignee_id, {"open": 0, "overdue": 0})
            bucket["open"] += 1
            if task.is_overdue(moment):
                bucket["overdue"] += 1

        rows: list[dict[str, Any]] = []
        for user in self._users.all():
            bucket = buckets.pop(user.id, {"open": 0, "overdue": 0})
            rows.append(
                {
                    "assignee_id": user.id,
                    "name": user.name,
                    "open_tasks": bucket["open"],
                    "overdue_tasks": bucket["overdue"],
                }
            )

        rows.sort(key=lambda row: (-row["open_tasks"], row["name"]))

        unassigned = buckets.pop(None, None)
        if unassigned:
            rows.append(
                {
                    "assignee_id": None,
                    "name": "(未指派)",
                    "open_tasks": unassigned["open"],
                    "overdue_tasks": unassigned["overdue"],
                }
            )
        return rows
