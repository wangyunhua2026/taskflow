"""REST 接口映射。

约定：
- 列表接口返回 ``{"items": [...]}``，详情/创建返回 ``{"data": {...}}``；
- 创建成功返回 201，删除成功返回 204（无正文）；
- 所有错误统一为 ``{"error": {"code", "message", "details"?}}``。
"""

from __future__ import annotations

from typing import Any

from ..domain.errors import ValidationError
from ..service.stats_service import StatsService
from ..service.task_service import TaskService
from ..service.user_service import UserService
from .router import Request, Response, Router

__all__ = ["build_router", "MAX_PAGE_SIZE"]

#: 单页最大条数，防止一次拉全表
MAX_PAGE_SIZE = 100
#: 默认每页条数
DEFAULT_PAGE_SIZE = 50


def build_router(
    tasks: TaskService,
    users: UserService,
    stats: StatsService,
) -> Router:
    """把服务层能力装配成路由表。

    Args:
        tasks: 任务服务。
        users: 用户服务。
        stats: 统计服务。

    Returns:
        已注册全部端点的 :class:`Router`。
    """
    router = Router()

    # ------------------------------------------------------------ 健康检查
    @router.get("/health")
    def health(_: Request) -> dict[str, Any]:
        return {"status": "ok"}

    # ---------------------------------------------------------------- 用户
    @router.get("/api/users")
    def list_users(_: Request) -> dict[str, Any]:
        return {"items": [user.to_dict() for user in users.list_users()]}

    @router.post("/api/users")
    def create_user(request: Request) -> Response:
        request.require("name", "email")
        user = users.create_user(
            name=request.body["name"],
            email=request.body["email"],
            role=request.body.get("role", "member"),
        )
        return Response(status=201, body={"data": user.to_dict()})

    @router.get("/api/users/{user_id}")
    def get_user(request: Request) -> dict[str, Any]:
        return {"data": users.get_user(request.param("user_id")).to_dict()}

    # ---------------------------------------------------------------- 任务
    @router.get("/api/tasks")
    def list_tasks(request: Request) -> dict[str, Any]:
        limit = max(1, min(request.query_int("limit", DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE))
        offset = max(0, request.query_int("offset", 0))
        items = tasks.list_tasks(
            status=request.query_list("status"),
            assignee_id=request.query.get("assignee_id"),
            priority=request.query_list("priority"),
            tag=request.query.get("tag"),
            keyword=request.query.get("q"),
            overdue_only=request.query_bool("overdue"),
            sort=request.query.get("sort", "priority"),
            limit=limit,
            offset=offset,
        )
        return {
            "items": [task.to_dict() for task in items],
            "limit": limit,
            "offset": offset,
            "count": len(items),
        }

    @router.post("/api/tasks")
    def create_task(request: Request) -> Response:
        request.require("title")
        task = tasks.create_task(
            title=request.body["title"],
            description=request.body.get("description", ""),
            priority=request.body.get("priority", "normal"),
            assignee_id=request.body.get("assignee_id"),
            due_at=request.body.get("due_at"),
            tags=request.body.get("tags"),
        )
        return Response(status=201, body={"data": task.to_dict()})

    @router.get("/api/tasks/{task_id}")
    def get_task(request: Request) -> dict[str, Any]:
        return {"data": tasks.get_task(request.param("task_id")).to_dict()}

    @router.patch("/api/tasks/{task_id}")
    def update_task(request: Request) -> dict[str, Any]:
        if not request.body:
            raise ValidationError("请求体不能为空")
        return {"data": tasks.update_task(request.param("task_id"), request.body).to_dict()}

    @router.delete("/api/tasks/{task_id}")
    def delete_task(request: Request) -> Response:
        tasks.delete_task(request.param("task_id"))
        return Response(status=204)

    @router.post("/api/tasks/{task_id}/status")
    def change_status(request: Request) -> dict[str, Any]:
        request.require("status")
        task = tasks.change_status(request.param("task_id"), request.body["status"])
        return {"data": task.to_dict()}

    @router.get("/api/tasks/{task_id}/comments")
    def list_comments(request: Request) -> dict[str, Any]:
        comments = tasks.list_comments(request.param("task_id"))
        return {"items": [comment.to_dict() for comment in comments]}

    @router.post("/api/tasks/{task_id}/comments")
    def add_comment(request: Request) -> Response:
        request.require("author_id", "content")
        comment = tasks.add_comment(
            request.param("task_id"),
            author_id=request.body["author_id"],
            content=request.body["content"],
        )
        return Response(status=201, body={"data": comment.to_dict()})

    # ---------------------------------------------------------------- 统计
    @router.get("/api/stats/overview")
    def stats_overview(_: Request) -> dict[str, Any]:
        return {"data": stats.overview()}

    @router.get("/api/stats/workload")
    def stats_workload(_: Request) -> dict[str, Any]:
        return {"items": stats.workload()}

    return router
