"""命令行入口。

设计要点：
- 全局参数（``--config`` / ``--storage`` / ``--data-dir`` / ``--json``）作用于所有子命令；
- 子命令只负责「收集参数 -> 调用服务 -> 打印结果」，不写业务规则；
- 所有业务异常统一在此捕获并转为退出码 1，避免抛栈给最终用户。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from typing import Any, Sequence

from ..config import Config, load_config
from ..container import Container
from ..domain.errors import AppError, ValidationError
from ..domain.models import Task
from ..utils.timeutil import humanize_duration, to_iso, utcnow

__all__ = ["main", "build_parser"]

TITLE_WIDTH = 32


# ---------------------------------------------------------------------- 解析器
def build_parser() -> argparse.ArgumentParser:
    """构造命令行解析器。"""
    parser = argparse.ArgumentParser(
        prog="taskflow",
        description="TaskFlow —— 轻量级任务与工单管理系统",
    )
    parser.add_argument("--config", help="配置文件路径（默认 config/default.json）")
    parser.add_argument("--storage", choices=("json", "memory"), help="覆盖存储后端")
    parser.add_argument("--data-dir", help="覆盖数据目录")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结果")

    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="启动 HTTP 服务")
    serve.add_argument("--port", type=int, help="监听端口")

    sub.add_parser("config", help="打印生效中的配置")

    user = sub.add_parser("user", help="用户管理")
    user_sub = user.add_subparsers(dest="action", required=True)
    user_add = user_sub.add_parser("add", help="新增用户")
    user_add.add_argument("--name", required=True)
    user_add.add_argument("--email", required=True)
    user_add.add_argument("--role", default="member", choices=("member", "admin"))
    user_sub.add_parser("list", help="列出用户")

    task = sub.add_parser("task", help="任务管理")
    task_sub = task.add_subparsers(dest="action", required=True)

    task_add = task_sub.add_parser("add", help="新增任务")
    task_add.add_argument("title")
    task_add.add_argument("-d", "--description", default="")
    task_add.add_argument("-p", "--priority", default="normal")
    task_add.add_argument("-a", "--assignee", help="指派人（用户 ID 或邮箱）")
    task_add.add_argument("--due", help="截止时间，如 2026-01-31 或 +3d；负数需写成 --due=-1d")
    task_add.add_argument("-t", "--tag", action="append", dest="tags", help="标签，可重复")

    task_list = task_sub.add_parser("list", help="查询任务")
    task_list.add_argument("--status", help="状态过滤，逗号分隔")
    task_list.add_argument("--assignee", help="指派人（ID / 邮箱 / none）")
    task_list.add_argument("--priority", help="优先级过滤，逗号分隔")
    task_list.add_argument("--tag", help="标签过滤")
    task_list.add_argument("-q", "--keyword", help="标题/描述关键字")
    task_list.add_argument("--overdue", action="store_true", help="只看逾期")
    task_list.add_argument("--sort", default="priority", choices=("priority", "due_at", "created_at", "updated_at"))
    task_list.add_argument("--limit", type=int, default=20)

    task_show = task_sub.add_parser("show", help="查看任务详情")
    task_show.add_argument("task_id")

    task_status = task_sub.add_parser("status", help="流转任务状态")
    task_status.add_argument("task_id")
    task_status.add_argument("target")

    task_assign = task_sub.add_parser("assign", help="指派任务")
    task_assign.add_argument("task_id")
    task_assign.add_argument("assignee", help="用户 ID / 邮箱 / none")

    task_comment = task_sub.add_parser("comment", help="添加评论")
    task_comment.add_argument("task_id")
    task_comment.add_argument("--author", required=True, help="评论人（ID / 邮箱）")
    task_comment.add_argument("--content", required=True)

    task_comments = task_sub.add_parser("comments", help="列出评论")
    task_comments.add_argument("task_id")

    task_delete = task_sub.add_parser("delete", help="删除任务（连带评论）")
    task_delete.add_argument("task_id")

    stats = sub.add_parser("stats", help="统计信息")
    stats.add_argument("--workload", action="store_true", help="改为输出成员负载")

    return parser


# ---------------------------------------------------------------------- 入口
def main(argv: Sequence[str] | None = None) -> int:
    """命令行主函数。

    Args:
        argv: 参数列表，默认取 ``sys.argv[1:]``。

    Returns:
        进程退出码：0 成功，1 业务错误。
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config, storage=args.storage, data_dir=args.data_dir)
        _setup_logging(config.log_level)
        container = Container.build(config)
        return _dispatch(args, container)
    except AppError as exc:
        print(f"错误[{exc.code}]: {exc.message}", file=sys.stderr)
        if exc.details:
            print(f"详情: {json.dumps(exc.details, ensure_ascii=False)}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 1


def _setup_logging(level: str) -> None:
    """按配置初始化日志（幂等）。"""
    logging.basicConfig(
        level=getattr(logging, str(level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )


def _dispatch(args: argparse.Namespace, container: Container) -> int:
    """按子命令分派。"""
    if args.command == "serve":
        from ..api.http_server import serve

        if args.port is not None:
            container = Container.build(container.config.with_overrides(port=args.port))
        serve(container)
        return 0
    if args.command == "config":
        return _print_config(container.config)
    if args.command == "user":
        return _handle_user(args, container)
    if args.command == "task":
        return _handle_task(args, container)
    if args.command == "stats":
        return _handle_stats(args, container)
    raise ValidationError(f"未知命令: {args.command}")


# ------------------------------------------------------------------ 子命令
def _print_config(config: Config) -> int:
    payload = {
        "host": config.host,
        "port": config.port,
        "storage": config.storage,
        "data_dir": str(config.data_path),
        "log_level": config.log_level,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _handle_user(args: argparse.Namespace, container: Container) -> int:
    service = container.user_service
    if args.action == "add":
        user = service.create_user(name=args.name, email=args.email, role=args.role)
        _emit(args, user.to_dict(), f"已创建用户 {user.name} <{user.email}> ({user.id})")
        return 0

    users = service.list_users()
    _emit(args, [user.to_dict() for user in users], None)
    if not args.json:
        rows = [[user.id, user.name, user.email, user.role.value] for user in users]
        _print_table(["ID", "姓名", "邮箱", "角色"], rows)
    return 0


def _handle_task(args: argparse.Namespace, container: Container) -> int:
    service = container.task_service
    if args.action == "add":
        assignee = _resolve_user(container, args.assignee) if args.assignee else None
        task = service.create_task(
            title=args.title,
            description=args.description,
            priority=args.priority,
            assignee_id=assignee,
            due_at=args.due,
            tags=args.tags,
        )
        _emit(args, task.to_dict(), f"已创建任务 {task.id}: {task.title}")
        return 0

    if args.action == "list":
        assignee = None
        if args.assignee:
            assignee = "none" if args.assignee.lower() == "none" else _resolve_user(container, args.assignee)
        tasks = service.list_tasks(
            status=args.status,
            assignee_id=assignee,
            priority=args.priority,
            tag=args.tag,
            keyword=args.keyword,
            overdue_only=args.overdue,
            sort=args.sort,
            limit=args.limit,
        )
        _emit(args, [task.to_dict() for task in tasks], None)
        if not args.json:
            _print_tasks(tasks)
        return 0

    if args.action == "show":
        task = service.get_task(args.task_id)
        comments = service.list_comments(task.id)
        if args.json:
            print(json.dumps({"data": task.to_dict(), "comments": [c.to_dict() for c in comments]},
                             ensure_ascii=False, indent=2))
            return 0
        _print_task_detail(task)
        if comments:
            print("\n评论:")
            for comment in comments:
                print(f"  [{to_iso(comment.created_at)}] {comment.author_id}: {comment.content}")
        return 0

    if args.action == "status":
        task = service.change_status(args.task_id, args.target)
        _emit(args, task.to_dict(), f"任务 {task.id} 状态已更新为 {task.status.value}")
        return 0

    if args.action == "assign":
        target = None if args.assignee.lower() == "none" else _resolve_user(container, args.assignee)
        task = service.assign(args.task_id, target)
        _emit(args, task.to_dict(), f"任务 {task.id} 已指派给 {task.assignee_id or '(未指派)'}")
        return 0

    if args.action == "comment":
        author = _resolve_user(container, args.author)
        comment = service.add_comment(args.task_id, author_id=author, content=args.content)
        _emit(args, comment.to_dict(), f"已添加评论 {comment.id}")
        return 0

    if args.action == "comments":
        comments = service.list_comments(args.task_id)
        _emit(args, [comment.to_dict() for comment in comments], None)
        if not args.json:
            _print_table(
                ["ID", "作者", "内容", "时间"],
                [[c.id, c.author_id, c.content, to_iso(c.created_at)] for c in comments],
            )
        return 0

    if args.action == "delete":
        service.delete_task(args.task_id)
        _emit(args, {"deleted": args.task_id}, f"已删除任务 {args.task_id}")
        return 0

    raise ValidationError(f"未知任务操作: {args.action}")


def _handle_stats(args: argparse.Namespace, container: Container) -> int:
    if args.workload:
        rows = container.stats_service.workload()
        _emit(args, rows, None)
        if not args.json:
            _print_table(
                ["指派人", "姓名", "未完成", "逾期"],
                [[row["assignee_id"] or "-", row["name"], row["open_tasks"], row["overdue_tasks"]] for row in rows],
            )
        return 0

    overview = container.stats_service.overview()
    print(json.dumps(overview, ensure_ascii=False, indent=2))
    return 0


# -------------------------------------------------------------------- 输出
def _emit(args: argparse.Namespace, raw: Any, message: str | None) -> None:
    """统一输出：``--json`` 时输出原始结构，否则输出人类可读文本。"""
    if getattr(args, "json", False):
        print(json.dumps(raw, ensure_ascii=False, indent=2))
    elif message:
        print(message)


def _print_tasks(tasks: list[Task]) -> None:
    """以表格形式打印任务列表。"""
    if not tasks:
        print("（没有符合条件的任务）")
        return
    now = utcnow()
    rows = []
    for task in tasks:
        title = task.title if len(task.title) <= TITLE_WIDTH else task.title[: TITLE_WIDTH - 1] + "…"
        due = to_iso(task.due_at) or "-"
        if task.is_overdue(now):
            due = f"!{due}"
        rows.append([task.id, task.status.value, task.priority.value, title, task.assignee_id or "-", due])
    _print_table(["ID", "状态", "优先级", "标题", "指派人", "截止时间"], rows)


def _print_task_detail(task: Task) -> None:
    """打印单任务详情。"""
    print(f"ID       : {task.id}")
    print(f"标题     : {task.title}")
    print(f"状态     : {task.status.value}")
    print(f"优先级   : {task.priority.value}")
    print(f"指派人   : {task.assignee_id or '(未指派)'}")
    print(f"标签     : {', '.join(task.tags) or '-'}")
    print(f"截止时间 : {to_iso(task.due_at) or '-'}")
    print(f"创建时间 : {to_iso(task.created_at)}")
    print(f"更新时间 : {to_iso(task.updated_at)}")
    if task.completed_at:
        print(f"完成时间 : {to_iso(task.completed_at)}")
    lead = task.lead_time()
    if lead is not None:
        print(f"交付周期 : {humanize_duration(lead)}")
    if task.description:
        print(f"\n描述:\n{task.description}")


def _print_table(headers: list[str], rows: list[list[Any]]) -> None:
    """打印等宽对齐的文本表格（按字符数对齐，中文略宽）。"""
    columns = len(headers)
    widths = [
        max([len(str(headers[index]))] + [len(str(row[index])) for row in rows])
        for index in range(columns)
    ]
    print("  ".join(str(header).ljust(widths[index]) for index, header in enumerate(headers)))
    print("  ".join("-" * width for width in widths))
    for row in rows:
        print("  ".join(str(cell).ljust(widths[index]) for index, cell in enumerate(row)))


def _resolve_user(container: Container, token: str) -> str:
    """把用户 ID 或邮箱解析为用户 ID。"""
    text = str(token or "").strip()
    if not text:
        raise ValidationError("必须指定用户", field="assignee")
    if container.user_service.find_user(text):
        return text
    normalized = text.lower()
    for user in container.user_service.list_users():
        if user.email == normalized:
            return user.id
    raise ValidationError(f"用户不存在: {text}", field="assignee")


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
