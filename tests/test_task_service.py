"""服务层测试：状态机、校验、过滤排序、级联删除与统计。"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from taskflow.domain.enums import Priority, TaskStatus
from taskflow.domain.errors import ConflictError, InvalidTransitionError, NotFoundError, ValidationError
from taskflow.repository.memory import (
    MemoryCommentRepository,
    MemoryTaskRepository,
    MemoryUserRepository,
)
from taskflow.service.stats_service import StatsService
from taskflow.service.task_service import TaskService
from taskflow.service.user_service import UserService

_NOW = datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc)


def _fixed_clock() -> datetime:
    return _NOW


class ServiceTestBase(unittest.TestCase):
    """构造一套只依赖内存仓储的服务。"""

    def setUp(self) -> None:
        self.task_repo = MemoryTaskRepository()
        self.user_repo = MemoryUserRepository()
        self.comment_repo = MemoryCommentRepository()
        self.users = UserService(self.user_repo)
        self.tasks = TaskService(self.task_repo, self.user_repo, self.comment_repo, clock=_fixed_clock)
        self.stats = StatsService(self.task_repo, self.user_repo, clock=_fixed_clock)
        self.alice = self.users.create_user(name="Alice", email="alice@example.com")
        self.bob = self.users.create_user(name="Bob", email="bob@example.com", role="admin")


class UserServiceTest(ServiceTestBase):
    """用户服务。"""

    def test_create_and_list(self) -> None:
        self.assertEqual(2, len(self.users.list_users()))
        self.assertEqual("alice@example.com", self.users.get_user(self.alice.id).email)

    def test_duplicate_email_rejected(self) -> None:
        with self.assertRaises(ConflictError):
            self.users.create_user(name="Alice2", email="ALICE@example.com")

    def test_invalid_email_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.users.create_user(name="Carol", email="carol.example.com")

    def test_empty_name_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.users.create_user(name="  ", email="x@example.com")


class TaskCreationTest(ServiceTestBase):
    """任务创建与校验。"""

    def test_create_defaults(self) -> None:
        task = self.tasks.create_task(title="写周报")
        self.assertEqual(TaskStatus.BACKLOG, task.status)
        self.assertEqual(Priority.NORMAL, task.priority)
        self.assertIsNone(task.assignee_id)
        self.assertEqual(_NOW, task.created_at)

    def test_title_required(self) -> None:
        with self.assertRaises(ValidationError):
            self.tasks.create_task(title="   ")

    def test_title_too_long(self) -> None:
        with self.assertRaises(ValidationError):
            self.tasks.create_task(title="x" * 201)

    def test_assignee_must_exist(self) -> None:
        with self.assertRaises(ValidationError):
            self.tasks.create_task(title="任务", assignee_id="usr_missing")

    def test_relative_due(self) -> None:
        task = self.tasks.create_task(title="任务", due_at="+3d")
        self.assertEqual(_NOW + timedelta(days=3), task.due_at)

    def test_invalid_due(self) -> None:
        with self.assertRaises(ValidationError):
            self.tasks.create_task(title="任务", due_at="明天")

    def test_tags_deduplicated(self) -> None:
        task = self.tasks.create_task(title="任务", tags=["bug", "bug", " api "])
        self.assertEqual(["bug", "api"], task.tags)

    def test_priority_parsed_and_invalid(self) -> None:
        task = self.tasks.create_task(title="任务", priority="URGENT")
        self.assertEqual(Priority.URGENT, task.priority)
        with self.assertRaises(ValidationError):
            self.tasks.create_task(title="任务", priority="立刻")


class TaskUpdateTest(ServiceTestBase):
    """局部更新与指派。"""

    def test_update_fields(self) -> None:
        task = self.tasks.create_task(title="旧标题")
        updated = self.tasks.update_task(task.id, {"title": "新标题", "description": "详情"})
        self.assertEqual("新标题", updated.title)
        self.assertEqual("详情", updated.description)

    def test_unknown_field_rejected(self) -> None:
        task = self.tasks.create_task(title="任务")
        with self.assertRaises(ValidationError):
            self.tasks.update_task(task.id, {"status": "done"})

    def test_empty_changes_rejected(self) -> None:
        task = self.tasks.create_task(title="任务")
        with self.assertRaises(ValidationError):
            self.tasks.update_task(task.id, {})

    def test_assign_and_unassign(self) -> None:
        task = self.tasks.create_task(title="任务")
        assigned = self.tasks.assign(task.id, self.alice.id)
        self.assertEqual(self.alice.id, assigned.assignee_id)
        cleared = self.tasks.assign(task.id, None)
        self.assertIsNone(cleared.assignee_id)

    def test_assign_missing_user_rejected(self) -> None:
        task = self.tasks.create_task(title="任务")
        with self.assertRaises(ValidationError):
            self.tasks.assign(task.id, "usr_missing")

    def test_missing_task_raises_not_found(self) -> None:
        with self.assertRaises(NotFoundError):
            self.tasks.update_task("task_missing", {"title": "x"})


class TaskStatusTest(ServiceTestBase):
    """状态机。"""

    def test_happy_path(self) -> None:
        task = self.tasks.create_task(title="任务")
        for state in ("todo", "in_progress", "review", "done"):
            task = self.tasks.change_status(task.id, state)
            self.assertEqual(state, task.status.value)
        self.assertEqual(_NOW, task.completed_at)
        self.assertEqual(timedelta(0), task.lead_time())

    def test_illegal_transition(self) -> None:
        task = self.tasks.create_task(title="任务")
        with self.assertRaises(InvalidTransitionError):
            self.tasks.change_status(task.id, TaskStatus.DONE)

    def test_same_status_is_noop(self) -> None:
        task = self.tasks.create_task(title="任务")
        same = self.tasks.change_status(task.id, "backlog")
        self.assertEqual(task.updated_at, same.updated_at)

    def test_reopen_clears_completed_at(self) -> None:
        task = self.tasks.create_task(title="任务")
        for state in ("todo", "in_progress", "review", "done", "todo"):
            task = self.tasks.change_status(task.id, state)
        self.assertIsNone(task.completed_at)

    def test_unknown_status_rejected(self) -> None:
        task = self.tasks.create_task(title="任务")
        with self.assertRaises(ValidationError):
            self.tasks.change_status(task.id, "archived")


class TaskQueryTest(ServiceTestBase):
    """过滤、排序与分页。"""

    def setUp(self) -> None:
        super().setUp()
        self.low = self.tasks.create_task(title="低优先", priority="low", assignee_id=self.alice.id)
        self.urgent = self.tasks.create_task(title="紧急缺陷", priority="urgent", tags=["bug"])
        self.overdue = self.tasks.create_task(
            title="已逾期", priority="high", due_at=_NOW - timedelta(days=1), assignee_id=self.bob.id
        )

    def test_filter_by_status(self) -> None:
        self.tasks.change_status(self.low.id, "todo")
        matched = self.tasks.list_tasks(status="todo")
        self.assertEqual([self.low.id], [task.id for task in matched])

    def test_filter_by_assignee_and_none(self) -> None:
        self.assertEqual(1, len(self.tasks.list_tasks(assignee_id=self.alice.id)))
        self.assertEqual(1, len(self.tasks.list_tasks(assignee_id="none")))

    def test_filter_by_tag_and_keyword(self) -> None:
        self.assertEqual([self.urgent.id], [task.id for task in self.tasks.list_tasks(tag="bug")])
        self.assertEqual(1, len(self.tasks.list_tasks(keyword="逾期")))

    def test_overdue_only(self) -> None:
        matched = self.tasks.list_tasks(overdue_only=True)
        self.assertEqual([self.overdue.id], [task.id for task in matched])

    def test_sorted_by_priority_desc(self) -> None:
        ordered = self.tasks.list_tasks(sort="priority")
        self.assertEqual([self.urgent.id, self.overdue.id, self.low.id], [task.id for task in ordered])

    def test_pagination(self) -> None:
        page = self.tasks.list_tasks(sort="priority", limit=2, offset=1)
        self.assertEqual(2, len(page))
        self.assertEqual(self.overdue.id, page[0].id)

    def test_bad_sort_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.tasks.list_tasks(sort="random")


class CommentAndDeleteTest(ServiceTestBase):
    """评论与级联删除。"""

    def test_add_and_list_comments(self) -> None:
        task = self.tasks.create_task(title="任务")
        self.tasks.add_comment(task.id, author_id=self.alice.id, content="第一条")
        self.tasks.add_comment(task.id, author_id=self.bob.id, content="第二条")
        self.assertEqual(2, len(self.tasks.list_comments(task.id)))

    def test_comment_requires_content(self) -> None:
        task = self.tasks.create_task(title="任务")
        with self.assertRaises(ValidationError):
            self.tasks.add_comment(task.id, author_id=self.alice.id, content="  ")

    def test_comment_requires_existing_author(self) -> None:
        task = self.tasks.create_task(title="任务")
        with self.assertRaises(ValidationError):
            self.tasks.add_comment(task.id, author_id="usr_missing", content="内容")

    def test_delete_cascades_comments(self) -> None:
        task = self.tasks.create_task(title="任务")
        self.tasks.add_comment(task.id, author_id=self.alice.id, content="内容")
        self.tasks.delete_task(task.id)
        self.assertEqual(0, self.task_repo.count())
        self.assertEqual(0, self.comment_repo.count())


class StatsServiceTest(ServiceTestBase):
    """统计聚合。"""

    def test_overview_counts(self) -> None:
        done = self.tasks.create_task(title="已完成")
        for state in ("todo", "in_progress", "review", "done"):
            self.tasks.change_status(done.id, state)
        self.tasks.create_task(title="未开始")
        self.tasks.create_task(title="逾期", due_at=_NOW - timedelta(days=2), assignee_id=self.alice.id)

        overview = self.stats.overview()
        self.assertEqual(3, overview["total"])
        self.assertEqual(2, overview["open"])
        self.assertEqual(1, overview["overdue"])
        self.assertEqual(1, overview["by_status"]["done"])
        self.assertAlmostEqual(0.3333, overview["completion_rate"], places=4)

    def test_workload(self) -> None:
        self.tasks.create_task(title="A", assignee_id=self.alice.id)
        self.tasks.create_task(title="B", assignee_id=self.alice.id)
        self.tasks.create_task(title="C")
        rows = self.stats.workload()
        self.assertEqual(self.alice.id, rows[0]["assignee_id"])
        self.assertEqual(2, rows[0]["open_tasks"])
        self.assertEqual(None, rows[-1]["assignee_id"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
