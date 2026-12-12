"""任务服务：任务全生命周期用例。

覆盖：创建、局部更新、状态流转（含状态机校验）、指派、删除（连带评论）、
评论、以及带过滤/排序/分页的列表查询。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Iterable

from ..domain.enums import ALLOWED_TRANSITIONS, Priority, TaskStatus, can_transition
from ..domain.errors import InvalidTransitionError, ValidationError
from ..domain.models import Comment, Task, User
from ..repository.base import InMemoryRepository
from ..utils.ids import new_id
from ..utils.timeutil import ensure_aware, parse_deadline, utcnow

__all__ = ["TaskService"]

#: 允许通过 ``update_task`` 修改的字段白名单
UPDATABLE_FIELDS = frozenset({"title", "description", "priority", "assignee_id", "due_at", "tags"})

MAX_TITLE_LENGTH = 200
MAX_TAGS = 10
MAX_TAG_LENGTH = 24

_FAR_FUTURE = datetime.max.replace(tzinfo=timezone.utc)


def _due_key(task: Task) -> datetime:
    """把可空截止时间映射为可排序的值（空值排最后）。"""
    return ensure_aware(task.due_at) if task.due_at else _FAR_FUTURE


#: 支持的排序键 -> 排序函数（稳定排序，多级键）
SORTERS: dict[str, Callable[[Task], Any]] = {
    "priority": lambda task: (-task.priority.weight, _due_key(task), ensure_aware(task.created_at)),
    "due_at": lambda task: (_due_key(task), -task.priority.weight),
    "created_at": lambda task: ensure_aware(task.created_at),
    "updated_at": lambda task: ensure_aware(task.updated_at),
}


def _as_list(value: Any) -> list[Any]:
    """把单值 / 逗号分隔字符串 / 可迭代对象统一成列表。"""
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, Iterable):
        return list(value)
    return [value]


class TaskService:
    """任务相关用例。"""

    def __init__(
        self,
        tasks: InMemoryRepository[Task],
        users: InMemoryRepository[User],
        comments: InMemoryRepository[Comment],
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        """注入仓储与时钟。

        Args:
            tasks: 任务仓储。
            users: 用户仓储（用于指派人 / 评论作者校验）。
            comments: 评论仓储。
            clock: 时钟函数，测试时可注入固定时间以获得确定性结果。
        """
        self._tasks = tasks
        self._users = users
        self._comments = comments
        self._clock = clock

    # ------------------------------------------------------------------ 创建
    def create_task(
        self,
        *,
        title: str,
        description: str = "",
        priority: Priority | str = Priority.NORMAL,
        assignee_id: str | None = None,
        due_at: datetime | str | None = None,
        tags: Iterable[str] | str | None = None,
    ) -> Task:
        """创建任务。

        Args:
            title: 标题，必填，最长 200 字符。
            description: 描述。
            priority: 优先级（``low``/``normal``/``high``/``urgent``）。
            assignee_id: 指派人 ID，必须已存在。
            due_at: 截止时间，支持 ``datetime`` 或 ``2026-01-01`` / ``+3d`` 形式字符串。
            tags: 标签列表（也接受逗号分隔字符串）。

        Returns:
            新建的任务实体。

        Raises:
            ValidationError: 标题为空/过长、指派人不存在、截止时间无法解析等。
        """
        now = self._clock()
        task = Task(
            id=new_id("task"),
            title=self._clean_title(title),
            description=str(description or "").strip(),
            priority=self._parse_priority(priority),
            assignee_id=self._validate_assignee(assignee_id),
            due_at=self._coerce_due(due_at, now),
            tags=self._normalize_tags(tags),
            created_at=now,
            updated_at=now,
        )
        return self._tasks.add(task)

    def update_task(self, task_id: str, changes: dict[str, Any]) -> Task:
        """局部更新任务字段。

        Args:
            task_id: 任务 ID。
            changes: 待更新字段，键必须在 :data:`UPDATABLE_FIELDS` 内。

        Returns:
            更新后的任务实体。

        Raises:
            ValidationError: 含未知字段或字段值不合法。
            NotFoundError: 任务不存在。
        """
        unknown = sorted(set(changes) - UPDATABLE_FIELDS)
        if unknown:
            raise ValidationError(
                f"不支持更新的字段: {', '.join(unknown)}",
                fields=unknown,
            )
        if not changes:
            raise ValidationError("没有需要更新的字段")

        task = self.get_task(task_id)
        now = self._clock()
        payload: dict[str, Any] = {}

        for key, value in changes.items():
            if key == "title":
                payload["title"] = self._clean_title(value)
            elif key == "description":
                payload["description"] = str(value or "").strip()
            elif key == "priority":
                payload["priority"] = self._parse_priority(value)
            elif key == "assignee_id":
                payload["assignee_id"] = self._validate_assignee(value)
            elif key == "due_at":
                payload["due_at"] = self._coerce_due(value, now)
            elif key == "tags":
                payload["tags"] = self._normalize_tags(value)

        payload["updated_at"] = now
        return self._tasks.save(task.evolve(**payload))

    # -------------------------------------------------------------- 状态流转
    def change_status(self, task_id: str, target: TaskStatus | str) -> Task:
        """按状态机流转任务状态。

        Args:
            task_id: 任务 ID。
            target: 目标状态。

        Returns:
            更新后的任务实体。

        Raises:
            InvalidTransitionError: 流转不被状态机允许。
            ValidationError: 目标状态非法。
        """
        task = self.get_task(task_id)
        destination = self._parse_status(target)
        if destination is task.status:
            return task
        if not can_transition(task.status, destination):
            allowed = sorted(state.value for state in ALLOWED_TRANSITIONS.get(task.status, ()))
            raise InvalidTransitionError(
                f"任务不能从 {task.status.value} 流转到 {destination.value}",
                current=task.status.value,
                target=destination.value,
                allowed=allowed,
            )

        now = self._clock()
        # 进入 DONE 时记录完成时间；离开 DONE 时清除，保证 lead_time 语义正确
        completed_at = now if destination is TaskStatus.DONE else None
        return self._tasks.save(
            task.evolve(status=destination, completed_at=completed_at, updated_at=now)
        )

    def assign(self, task_id: str, assignee_id: str | None) -> Task:
        """指派 / 取消指派任务。"""
        return self.update_task(task_id, {"assignee_id": assignee_id})

    # ------------------------------------------------------------------ 删除
    def delete_task(self, task_id: str) -> None:
        """删除任务，并连带删除其全部评论（保持数据一致性）。"""
        task = self.get_task(task_id)
        self._tasks.delete(task.id)
        for comment in self._comments.query(lambda item: item.task_id == task.id):
            self._comments.delete(comment.id)

    # ------------------------------------------------------------------ 读取
    def get_task(self, task_id: str) -> Task:
        """按 ID 取任务。

        Raises:
            NotFoundError: 任务不存在。
        """
        return self._tasks.get(task_id)

    def list_tasks(
        self,
        *,
        status: Any = None,
        assignee_id: str | None = None,
        priority: Any = None,
        tag: str | None = None,
        keyword: str | None = None,
        overdue_only: bool = False,
        sort: str = "priority",
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Task]:
        """条件查询任务列表。

        Args:
            status: 一个或多个状态（可传逗号分隔字符串）。
            assignee_id: 按指派人过滤；传 ``"none"`` 表示未指派。
            priority: 一个或多个优先级。
            tag: 标签过滤（精确匹配）。
            keyword: 标题/描述关键字（大小写不敏感子串匹配）。
            overdue_only: 仅返回已逾期任务。
            sort: 排序键，见 :data:`SORTERS`。
            limit: 返回条数上限；``None`` 表示不限制。
            offset: 跳过条数，用于分页。

        Returns:
            排序、分页后的任务列表。

        Raises:
            ValidationError: 排序键或状态/优先级取值非法。
        """
        sorter = SORTERS.get(sort)
        if sorter is None:
            raise ValidationError(
                f"不支持的排序字段: {sort}", allowed=sorted(SORTERS)
            )

        now = self._clock()
        status_filter = {self._parse_status(item) for item in _as_list(status)}
        priority_filter = {self._parse_priority(item) for item in _as_list(priority)}
        assignee_filter = (assignee_id or "").strip() or None
        keyword_lower = (keyword or "").strip().lower()

        result: list[Task] = []
        for task in self._tasks.all():
            if status_filter and task.status not in status_filter:
                continue
            if priority_filter and task.priority not in priority_filter:
                continue
            if assignee_filter is not None:
                if assignee_filter.lower() == "none":
                    if task.assignee_id is not None:
                        continue
                elif task.assignee_id != assignee_filter:
                    continue
            if tag and tag not in task.tags:
                continue
            if keyword_lower and keyword_lower not in (
                f"{task.title}\n{task.description}".lower()
            ):
                continue
            if overdue_only and not task.is_overdue(now):
                continue
            result.append(task)

        result.sort(key=sorter)
        if offset:
            result = result[offset:]
        if limit is not None:
            result = result[:limit]
        return result

    # ------------------------------------------------------------------ 评论
    def add_comment(self, task_id: str, *, author_id: str, content: str) -> Comment:
        """为任务添加评论。

        Args:
            task_id: 任务 ID。
            author_id: 评论作者 ID，必须已存在。
            content: 评论正文，去空格后不能为空。

        Returns:
            新建的评论实体。
        """
        task = self.get_task(task_id)
        clean_content = str(content or "").strip()
        if not clean_content:
            raise ValidationError("评论内容不能为空", field="content")
        if not author_id or not self._users.exists(author_id):
            raise ValidationError(f"评论作者不存在: {author_id}", field="author_id")

        comment = Comment(
            id=new_id("cmt"),
            task_id=task.id,
            author_id=author_id,
            content=clean_content,
            created_at=self._clock(),
        )
        return self._comments.add(comment)

    def list_comments(self, task_id: str) -> list[Comment]:
        """按时间升序列出任务评论；任务不存在时抛 ``NotFoundError``。"""
        task = self.get_task(task_id)
        return sorted(
            self._comments.query(lambda item: item.task_id == task.id),
            key=lambda item: item.created_at,
        )

    # ------------------------------------------------------------------ 私有
    def _clean_title(self, title: Any) -> str:
        clean = str(title or "").strip()
        if not clean:
            raise ValidationError("任务标题不能为空", field="title")
        if len(clean) > MAX_TITLE_LENGTH:
            raise ValidationError(
                f"任务标题不能超过 {MAX_TITLE_LENGTH} 个字符", field="title", length=len(clean)
            )
        return clean

    def _validate_assignee(self, assignee_id: Any) -> str | None:
        if assignee_id in (None, ""):
            return None
        key = str(assignee_id).strip()
        if not self._users.exists(key):
            raise ValidationError(f"指派人不存在: {key}", field="assignee_id")
        return key

    def _coerce_due(self, value: Any, now: datetime) -> datetime | None:
        if value in (None, ""):
            return None
        if isinstance(value, datetime):
            return ensure_aware(value)
        try:
            return parse_deadline(str(value), now=now)
        except ValueError as exc:
            raise ValidationError(str(exc), field="due_at") from exc

    def _normalize_tags(self, tags: Any) -> list[str]:
        cleaned: list[str] = []
        for raw in _as_list(tags):
            tag = str(raw).strip()
            if not tag:
                continue
            if len(tag) > MAX_TAG_LENGTH:
                raise ValidationError(
                    f"标签长度不能超过 {MAX_TAG_LENGTH} 个字符", field="tags", tag=tag
                )
            if tag not in cleaned:
                cleaned.append(tag)
        if len(cleaned) > MAX_TAGS:
            raise ValidationError(f"标签数量不能超过 {MAX_TAGS} 个", field="tags")
        return cleaned

    def _parse_status(self, value: Any) -> TaskStatus:
        try:
            return TaskStatus.parse(value)
        except ValueError as exc:
            raise ValidationError(str(exc), field="status") from exc

    def _parse_priority(self, value: Any) -> Priority:
        try:
            return Priority.parse(value)
        except ValueError as exc:
            raise ValidationError(str(exc), field="priority") from exc
