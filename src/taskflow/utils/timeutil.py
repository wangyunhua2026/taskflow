"""时间处理工具。

设计原则：
1. 全系统统一使用「带时区的 UTC 时间」，避免跨时区比较抛 ``TypeError``；
2. 对外序列化统一为 ISO-8601 字符串，UTC 时区以 ``Z`` 结尾；
3. 业务侧允许用户用相对表达式（``+3d`` / ``+8h`` / ``+2w``）描述截止时间。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

__all__ = [
    "utcnow",
    "ensure_aware",
    "to_iso",
    "from_iso",
    "parse_deadline",
    "humanize_duration",
]

# 相对时间表达式支持的单位 -> timedelta 关键字
_RELATIVE_UNITS = {"h": "hours", "d": "days", "w": "weeks"}


def utcnow() -> datetime:
    """返回当前 UTC 时间（带时区信息，可作为全局时钟注入点）。"""
    return datetime.now(timezone.utc)


def ensure_aware(dt: datetime) -> datetime:
    """把 naive datetime 视为 UTC，保证比较/排序时不会抛异常。"""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def to_iso(dt: datetime | None) -> str | None:
    """序列化为 ISO-8601 字符串；``None`` 原样返回。"""
    if dt is None:
        return None
    return ensure_aware(dt).isoformat().replace("+00:00", "Z")


def from_iso(text: str | None) -> datetime | None:
    """解析 ISO-8601 字符串，兼容以 ``Z`` 结尾的 UTC 写法。"""
    if not text:
        return None
    raw = str(text).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    return ensure_aware(datetime.fromisoformat(raw))


def parse_deadline(text: str, *, now: datetime | None = None) -> datetime:
    """解析截止时间，支持绝对时间与相对表达式。

    Args:
        text: ``2026-01-01`` / ``2026-01-01T10:00:00Z`` / ``+3d`` / ``+8h`` / ``+2w``。
        now: 相对时间的基准时刻，默认取当前 UTC 时间。

    Returns:
        带时区的 UTC ``datetime``。

    Raises:
        ValueError: 表达式无法解析时抛出。
    """
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("截止时间不能为空")

    if raw[0] in "+-" and raw[-1].isalpha():
        unit = raw[-1].lower()
        if unit not in _RELATIVE_UNITS:
            raise ValueError(f"不支持的时间单位: {unit}")
        try:
            amount = int(raw[1:-1])
        except ValueError as exc:
            raise ValueError(f"无法解析相对时间: {text}") from exc
        delta = timedelta(**{_RELATIVE_UNITS[unit]: amount})
        base = ensure_aware(now or utcnow())
        return base + delta if raw[0] == "+" else base - delta

    parsed = from_iso(raw)
    if parsed is None:
        raise ValueError(f"无法解析时间: {text}")
    return parsed


def humanize_duration(delta: timedelta) -> str:
    """把时间差格式化为中文可读文本，如 ``3天2小时`` / ``45分钟``。"""
    total = int(delta.total_seconds())
    sign = "-" if total < 0 else ""
    total = abs(total)
    days, remainder = divmod(total, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes = remainder // 60
    if days:
        return f"{sign}{days}天{hours}小时"
    if hours:
        return f"{sign}{hours}小时{minutes}分"
    return f"{sign}{minutes}分钟"
