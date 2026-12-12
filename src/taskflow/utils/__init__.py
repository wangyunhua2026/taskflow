"""通用工具：主键生成与时间处理。

该包只包含无状态函数，不依赖项目内其他模块（除自身外），
因此可以被领域层、服务层、接口层任意复用。
"""

from __future__ import annotations

__all__ = ["ids", "timeutil"]
