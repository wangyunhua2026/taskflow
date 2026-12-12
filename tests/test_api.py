"""接口层测试：不经网络，直接向 Router 派发请求。"""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from taskflow.api.handlers import build_router
from taskflow.repository.memory import (
    MemoryCommentRepository,
    MemoryTaskRepository,
    MemoryUserRepository,
)
from taskflow.service.stats_service import StatsService
from taskflow.service.task_service import TaskService
from taskflow.service.user_service import UserService

_NOW = datetime(2026, 5, 1, 9, 0, tzinfo=timezone.utc)


def _fixed_clock() -> datetime:
    return _NOW


class ApiTest(unittest.TestCase):
    """覆盖主要端点的状态码与响应结构。"""

    def setUp(self) -> None:
        task_repo = MemoryTaskRepository()
        user_repo = MemoryUserRepository()
        comment_repo = MemoryCommentRepository()
        task_service = TaskService(task_repo, user_repo, comment_repo, clock=_fixed_clock)
        user_service = UserService(user_repo)
        stats_service = StatsService(task_repo, user_repo, clock=_fixed_clock)
        self.router = build_router(task_service, user_service, stats_service)

    # ------------------------------------------------------------ 辅助方法
    def call(self, method: str, path: str, *, query=None, body=None):
        return self.router.dispatch(method, path, query=query, body=body)

    def create_user(self, name: str = "Alice", email: str = "alice@example.com") -> str:
        response = self.call("POST", "/api/users", body={"name": name, "email": email})
        self.assertEqual(201, response.status)
        return response.body["data"]["id"]

    def create_task(self, **body) -> str:
        payload = {"title": "示例任务", **body}
        response = self.call("POST", "/api/tasks", body=payload)
        self.assertEqual(201, response.status)
        return response.body["data"]["id"]

    # ---------------------------------------------------------------- 用例
    def test_health(self) -> None:
        response = self.call("GET", "/health")
        self.assertEqual(200, response.status)
        self.assertEqual({"status": "ok"}, response.body)

    def test_create_and_get_user(self) -> None:
        user_id = self.create_user()
        response = self.call("GET", f"/api/users/{user_id}")
        self.assertEqual(200, response.status)
        self.assertEqual("Alice", response.body["data"]["name"])

    def test_user_validation_error(self) -> None:
        response = self.call("POST", "/api/users", body={"name": "Alice"})
        self.assertEqual(400, response.status)
        self.assertEqual("validation_error", response.body["error"]["code"])

    def test_duplicate_email_conflict(self) -> None:
        self.create_user()
        response = self.call("POST", "/api/users", body={"name": "Alice", "email": "alice@example.com"})
        self.assertEqual(409, response.status)

    def test_create_task(self) -> None:
        user_id = self.create_user()
        response = self.call(
            "POST",
            "/api/tasks",
            body={"title": "修复登录", "priority": "high", "assignee_id": user_id, "due_at": "+2d", "tags": ["bug"]},
        )
        self.assertEqual(201, response.status)
        self.assertEqual("high", response.body["data"]["priority"])
        self.assertEqual(["bug"], response.body["data"]["tags"])

    def test_list_tasks_with_filters(self) -> None:
        task_id = self.create_task(title="紧急缺陷", priority="urgent")
        self.create_task(title="普通任务")
        response = self.call("GET", "/api/tasks", query={"priority": "urgent", "limit": "10"})
        self.assertEqual(200, response.status)
        self.assertEqual(1, response.body["count"])
        self.assertEqual(task_id, response.body["items"][0]["id"])

    def test_patch_task(self) -> None:
        task_id = self.create_task()
        response = self.call("PATCH", f"/api/tasks/{task_id}", body={"title": "改过的标题"})
        self.assertEqual(200, response.status)
        self.assertEqual("改过的标题", response.body["data"]["title"])

    def test_patch_rejects_illegal_field(self) -> None:
        task_id = self.create_task()
        response = self.call("PATCH", f"/api/tasks/{task_id}", body={"status": "done"})
        self.assertEqual(400, response.status)

    def test_status_transition(self) -> None:
        task_id = self.create_task()
        response = self.call("POST", f"/api/tasks/{task_id}/status", body={"status": "todo"})
        self.assertEqual(200, response.status)
        self.assertEqual("todo", response.body["data"]["status"])

    def test_illegal_transition_returns_409(self) -> None:
        task_id = self.create_task()
        response = self.call("POST", f"/api/tasks/{task_id}/status", body={"status": "done"})
        self.assertEqual(409, response.status)
        self.assertEqual("invalid_transition", response.body["error"]["code"])

    def test_comments(self) -> None:
        user_id = self.create_user()
        task_id = self.create_task()
        created = self.call(
            "POST",
            f"/api/tasks/{task_id}/comments",
            body={"author_id": user_id, "content": "收到"},
        )
        self.assertEqual(201, created.status)
        listed = self.call("GET", f"/api/tasks/{task_id}/comments")
        self.assertEqual(1, len(listed.body["items"]))

    def test_delete_task(self) -> None:
        task_id = self.create_task()
        response = self.call("DELETE", f"/api/tasks/{task_id}")
        self.assertEqual(204, response.status)
        self.assertEqual(404, self.call("GET", f"/api/tasks/{task_id}").status)

    def test_stats_endpoints(self) -> None:
        self.create_task()
        overview = self.call("GET", "/api/stats/overview")
        self.assertEqual(1, overview.body["data"]["total"])
        workload = self.call("GET", "/api/stats/workload")
        self.assertEqual(200, workload.status)

    def test_unknown_route_returns_404(self) -> None:
        response = self.call("GET", "/api/unknown")
        self.assertEqual(404, response.status)
        self.assertEqual("not_found", response.body["error"]["code"])

    def test_wrong_method_returns_405(self) -> None:
        response = self.call("PUT", "/api/tasks")
        self.assertEqual(405, response.status)
        self.assertEqual("method_not_allowed", response.body["error"]["code"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
