"""仓储层：实体集合的读写抽象与两种实现（内存 / JSON 文件）。

对外只暴露「按主键增删改查 + 条件查询」这一组最小心智模型，
持久化细节（何时落盘、落盘格式）由子类通过钩子决定。
"""

from __future__ import annotations

__all__ = ["base", "memory", "json_file"]
