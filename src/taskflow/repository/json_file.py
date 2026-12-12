"""JSON 文件仓储实现。

每个实体类型对应一个 JSON 文件（如 ``data/tasks.json``），文件内容为实体字典数组。
写入采用「临时文件 + ``os.replace``」的原子替换策略，避免进程中断导致半截文件。
单文件快照足以支撑中小规模数据（万级以下），更大规模应替换为数据库实现。
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, TypeVar

from ..domain.errors import StorageError
from ..domain.models import Comment, Task, User
from .base import InMemoryRepository

__all__ = [
    "JsonFileRepository",
    "JsonTaskRepository",
    "JsonUserRepository",
    "JsonCommentRepository",
]

T = TypeVar("T")


class JsonFileRepository(InMemoryRepository[T]):
    """把全量快照写入单个 JSON 文件的仓储基类。"""

    def __init__(self, path: str | Path) -> None:
        """指定快照文件路径，并立即加载已有数据。

        Args:
            path: JSON 快照文件路径；父目录不存在时会自动创建。
        """
        self._path = Path(path)
        super().__init__()

    # -------------------------------------------------------------- 钩子实现
    def _load(self) -> None:
        """读取快照文件；文件不存在时视作空集合。"""
        if not self._path.exists():
            self._items = {}
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8") or "[]")
        except (OSError, json.JSONDecodeError) as exc:
            raise StorageError(f"读取快照失败: {self._path}", reason=str(exc)) from exc
        if not isinstance(raw, list):
            raise StorageError(f"快照格式错误（期望数组）: {self._path}")
        self._items = {
            self._key(item): item for item in (self._decode(row) for row in raw)
        }

    def _persist(self) -> None:
        """原子写入快照：写临时文件 -> fsync -> 替换目标文件。"""
        payload = [self._encode(item) for item in self._items.values()]
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            handle, tmp_name = tempfile.mkstemp(dir=str(self._path.parent), suffix=".tmp")
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as stream:
                    json.dump(payload, stream, ensure_ascii=False, indent=2)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(tmp_name, self._path)
            except BaseException:
                # 任一步失败都要清理临时文件，避免垃圾残留
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
                raise
        except OSError as exc:
            raise StorageError(f"写入快照失败: {self._path}", reason=str(exc)) from exc

    # ------------------------------------------------------------ 子类契约
    def _encode(self, item: T) -> dict[str, Any]:
        """实体 -> 可 JSON 化字典。"""
        raise NotImplementedError

    def _decode(self, data: dict[str, Any]) -> T:
        """可 JSON 化字典 -> 实体。"""
        raise NotImplementedError


class JsonTaskRepository(JsonFileRepository[Task]):
    """任务 JSON 仓储。"""

    entity_name = "任务"

    def _key(self, item: Task) -> str:
        return item.id

    def _encode(self, item: Task) -> dict[str, Any]:
        return item.to_dict()

    def _decode(self, data: dict[str, Any]) -> Task:
        return Task.from_dict(data)


class JsonUserRepository(JsonFileRepository[User]):
    """用户 JSON 仓储。"""

    entity_name = "用户"

    def _key(self, item: User) -> str:
        return item.id

    def _encode(self, item: User) -> dict[str, Any]:
        return item.to_dict()

    def _decode(self, data: dict[str, Any]) -> User:
        return User.from_dict(data)


class JsonCommentRepository(JsonFileRepository[Comment]):
    """评论 JSON 仓储。"""

    entity_name = "评论"

    def _key(self, item: Comment) -> str:
        return item.id

    def _encode(self, item: Comment) -> dict[str, Any]:
        return item.to_dict()

    def _decode(self, data: dict[str, Any]) -> Comment:
        return Comment.from_dict(data)
