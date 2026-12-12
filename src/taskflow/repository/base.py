"""仓储基类。

:class:`InMemoryRepository` 用「主键 -> 实体」的字典保存全部数据，并提供两个钩子：

- ``_load()``：实例化时调用一次，用于从外部加载历史数据；
- ``_persist()``：每次写入后调用，用于把当前快照刷到外部存储。

默认钩子都是空实现，因此该类本身即可作为纯内存实现被直接继承使用。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable, Generic, Iterator, TypeVar

from ..domain.errors import ConflictError, NotFoundError

__all__ = ["InMemoryRepository"]

T = TypeVar("T")


class InMemoryRepository(ABC, Generic[T]):
    """以字典为存储介质的通用仓储。"""

    #: 实体中文名，仅用于错误提示
    entity_name = "实体"

    def __init__(self) -> None:
        self._items: dict[str, T] = {}
        self._load()

    # ------------------------------------------------------------ 子类契约
    @abstractmethod
    def _key(self, item: T) -> str:
        """返回实体主键。"""

    def _load(self) -> None:
        """从外部存储加载快照到 ``self._items``，默认无操作。"""

    def _persist(self) -> None:
        """把 ``self._items`` 刷到外部存储，默认无操作。"""

    # ---------------------------------------------------------------- 写入
    def add(self, item: T) -> T:
        """新增实体；主键重复时抛 :class:`ConflictError`。"""
        key = self._key(item)
        if key in self._items:
            raise ConflictError(f"{self.entity_name}已存在: {key}", key=key)
        self._items[key] = item
        self._persist()
        return item

    def save(self, item: T) -> T:
        """按主键覆盖写入（不存在则插入）。"""
        self._items[self._key(item)] = item
        self._persist()
        return item

    def delete(self, key: str) -> None:
        """按主键删除；不存在时抛 :class:`NotFoundError`。"""
        if key not in self._items:
            raise NotFoundError(f"{self.entity_name}不存在: {key}", key=key)
        del self._items[key]
        self._persist()

    def clear(self) -> None:
        """清空全部数据并刷新存储。"""
        self._items.clear()
        self._persist()

    # ---------------------------------------------------------------- 读取
    def get(self, key: str) -> T:
        """按主键读取；不存在时抛 :class:`NotFoundError`。"""
        try:
            return self._items[key]
        except KeyError as exc:
            raise NotFoundError(f"{self.entity_name}不存在: {key}", key=key) from exc

    def find(self, key: str) -> T | None:
        """按主键读取，不存在时返回 ``None``。"""
        return self._items.get(key)

    def exists(self, key: str) -> bool:
        """判断主键是否存在。"""
        return key in self._items

    def all(self) -> list[T]:
        """返回全部实体的浅拷贝列表。"""
        return list(self._items.values())

    def query(self, predicate: Callable[[T], bool] | None = None) -> list[T]:
        """按条件过滤，``predicate`` 为空时等价于 :meth:`all`。"""
        items = self.all()
        if predicate is None:
            return items
        return [item for item in items if predicate(item)]

    def count(self) -> int:
        """实体数量。"""
        return len(self._items)

    # ------------------------------------------------------------ 容器协议
    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self) -> Iterator[T]:
        return iter(list(self._items.values()))

    def __contains__(self, key: object) -> bool:
        return key in self._items
