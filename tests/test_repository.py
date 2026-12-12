"""仓储层测试：内存实现语义 + JSON 文件持久化往返。"""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from taskflow.domain.errors import ConflictError, NotFoundError
from taskflow.domain.models import Task
from taskflow.repository.json_file import JsonTaskRepository
from taskflow.repository.memory import MemoryTaskRepository

_NOW = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)


def _task(task_id: str = "task_1", title: str = "示例任务") -> Task:
    return Task(id=task_id, title=title, created_at=_NOW, updated_at=_NOW)


class MemoryRepositoryTest(unittest.TestCase):
    """验证通用仓储的基础语义。"""

    def setUp(self) -> None:
        self.repo = MemoryTaskRepository()

    def test_add_and_get(self) -> None:
        task = self.repo.add(_task())
        self.assertIs(task, self.repo.get("task_1"))
        self.assertEqual(1, self.repo.count())
        self.assertTrue(self.repo.exists("task_1"))
        self.assertIn("task_1", self.repo)

    def test_add_duplicate_raises_conflict(self) -> None:
        self.repo.add(_task())
        with self.assertRaises(ConflictError):
            self.repo.add(_task(title="另一个标题"))

    def test_get_missing_raises_not_found(self) -> None:
        with self.assertRaises(NotFoundError):
            self.repo.get("nope")
        self.assertIsNone(self.repo.find("nope"))

    def test_delete(self) -> None:
        self.repo.add(_task())
        self.repo.delete("task_1")
        self.assertEqual(0, self.repo.count())
        with self.assertRaises(NotFoundError):
            self.repo.delete("task_1")

    def test_save_upserts(self) -> None:
        self.repo.add(_task())
        self.repo.save(_task(title="新标题"))
        self.assertEqual("新标题", self.repo.get("task_1").title)

    def test_query(self) -> None:
        self.repo.add(_task("task_1", "日报"))
        self.repo.add(_task("task_2", "月报"))
        matched = self.repo.query(lambda item: "报" in item.title)
        self.assertEqual(2, len(matched))
        self.assertEqual(1, len(self.repo.query(lambda item: item.id == "task_2")))


class JsonRepositoryTest(unittest.TestCase):
    """验证 JSON 文件仓储的持久化能力。"""

    def test_persist_and_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "tasks.json"
            repo = JsonTaskRepository(path)
            repo.add(_task())

            self.assertTrue(path.exists())
            reloaded = JsonTaskRepository(path)
            self.assertEqual(1, reloaded.count())
            self.assertEqual("示例任务", reloaded.get("task_1").title)
            self.assertEqual(_NOW, reloaded.get("task_1").created_at)

    def test_delete_persists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.json"
            repo = JsonTaskRepository(path)
            repo.add(_task())
            repo.delete("task_1")
            self.assertEqual(0, JsonTaskRepository(path).count())

    def test_missing_file_is_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = JsonTaskRepository(Path(tmp) / "absent.json")
            self.assertEqual(0, repo.count())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
