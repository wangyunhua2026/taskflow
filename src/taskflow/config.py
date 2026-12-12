"""配置加载。

优先级（后者覆盖前者）：内置默认值 < ``config/default.json``（或 ``TASKFLOW_CONFIG``
指定的文件） < 环境变量。命令行参数在 :mod:`taskflow.cli.main` 中再做一次覆盖。

支持的环境变量：
``TASKFLOW_CONFIG`` / ``TASKFLOW_HOST`` / ``TASKFLOW_PORT`` /
``TASKFLOW_STORAGE`` / ``TASKFLOW_DATA_DIR`` / ``TASKFLOW_LOG_LEVEL``。
"""

from __future__ import annotations

import dataclasses
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = ["Config", "DEFAULT_CONFIG_PATH", "load_config"]

#: 项目根目录下的默认配置文件
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "default.json"

#: 环境变量 -> 配置字段
_ENV_KEYS: dict[str, str] = {
    "TASKFLOW_HOST": "host",
    "TASKFLOW_PORT": "port",
    "TASKFLOW_STORAGE": "storage",
    "TASKFLOW_DATA_DIR": "data_dir",
    "TASKFLOW_LOG_LEVEL": "log_level",
}

#: 支持的存储后端
_STORAGE_CHOICES = ("json", "memory")


@dataclass(frozen=True)
class Config:
    """运行期配置（不可变，避免运行中被意外改写）。"""

    host: str = "127.0.0.1"
    port: int = 8080
    storage: str = "json"
    data_dir: str = "data"
    log_level: str = "INFO"

    def validate(self) -> None:
        """校验配置合法性。

        Raises:
            ValueError: 存在非法配置项时抛出。
        """
        if self.storage not in _STORAGE_CHOICES:
            raise ValueError(f"storage 必须是 {'/'.join(_STORAGE_CHOICES)}，当前为 {self.storage!r}")
        if not 0 < int(self.port) < 65536:
            raise ValueError(f"port 必须在 1-65535 之间，当前为 {self.port!r}")
        if not str(self.data_dir).strip():
            raise ValueError("data_dir 不能为空")

    @property
    def data_path(self) -> Path:
        """数据目录的 ``Path`` 形式。"""
        return Path(self.data_dir)

    def with_overrides(self, **changes: Any) -> "Config":
        """返回覆盖部分字段后的新配置（``None`` 值会被忽略）。"""
        payload = {k: v for k, v in changes.items() if v is not None}
        return dataclasses.replace(self, **payload)


def _read_json(path: Path) -> dict[str, Any]:
    """读取配置文件，返回字典。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"配置文件解析失败: {path} ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"配置文件顶层必须是对象: {path}")
    return data


def _from_env() -> dict[str, Any]:
    """从环境变量读取覆盖项。"""
    values: dict[str, Any] = {}
    for env_key, field_name in _ENV_KEYS.items():
        raw = os.environ.get(env_key)
        if raw is None or raw == "":
            continue
        if field_name == "port":
            try:
                values[field_name] = int(raw)
            except ValueError as exc:
                raise ValueError(f"环境变量 {env_key} 必须是整数: {raw!r}") from exc
        else:
            values[field_name] = raw
    return values


def load_config(path: str | Path | None = None, **overrides: Any) -> Config:
    """按优先级合并配置并校验。

    Args:
        path: 配置文件路径；缺省取 ``TASKFLOW_CONFIG`` 或 :data:`DEFAULT_CONFIG_PATH`。
        **overrides: 调用方显式覆盖项（通常来自命令行参数），优先级最高。

    Returns:
        校验通过的 :class:`Config` 实例。
    """
    candidate = Path(path) if path else Path(os.environ.get("TASKFLOW_CONFIG", DEFAULT_CONFIG_PATH))

    values: dict[str, Any] = {}
    if candidate.exists():
        values.update(_read_json(candidate))
    values.update(_from_env())
    values.update({k: v for k, v in overrides.items() if v is not None})

    allowed = {field.name for field in dataclasses.fields(Config)}
    unknown = sorted(set(values) - allowed)
    if unknown:
        raise ValueError(f"未知配置项: {', '.join(unknown)}（可用：{', '.join(sorted(allowed))}）")

    config = Config(**values)
    config.validate()
    return config
