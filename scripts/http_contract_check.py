#!/usr/bin/env python3
"""HTTP 契约校验脚本（CI 与本地共用，仅依赖标准库）。

自己起一个服务（默认端口 8137、内存存储），按 REST 顺序发真实请求，
逐条校验状态码与关键响应字段，最后关闭服务：

    python scripts/http_contract_check.py            # 默认端口 8137
    python scripts/http_contract_check.py --port 9000

之所以用 Python 而不是 bash/curl：同一份脚本可在 Windows、Linux、macOS 上直接运行，
CI 与本地验证的代码完全一致，也避免 shell 引号差异带来的不确定性。

退出码：0 全部通过；1 有断言失败或服务未能启动。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ""


def build_env() -> dict[str, str]:
    """让子进程与当前脚本都能 import 到 src 下的 taskflow。"""
    env = dict(os.environ)
    src = str(ROOT / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = src + (os.pathsep + existing if existing else "")
    return env


def request(method: str, path: str, payload: object | None = None) -> tuple[int, object]:
    """发请求并返回 (状态码, 解析后的 JSON 或原始文本)，4xx/5xx 不抛异常。"""
    data = None
    headers: dict[str, str] = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"

    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, _parse(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, _parse(exc.read())


def _parse(raw: bytes) -> object:
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError:
        return raw.decode("utf-8", "replace")


class Checker:
    """收集断言结果，最后统一汇总。"""

    def __init__(self) -> None:
        self.results: list[tuple[str, int, int]] = []

    def expect(self, name: str, expected: int, method: str, path: str, payload: object | None = None) -> object:
        status, body = request(method, path, payload)
        self.results.append((name, expected, status))
        if status != expected:
            print(f"FAIL  {name}: 期望 {expected}，实际 {status}")
            print(f"      {method} {path} -> {body}")
            raise SystemExit(1)
        print(f"PASS  {name} -> {status}")
        return body

    def expect_code(self, name: str, body: object, field: str, expected: object) -> None:
        actual = body
        for part in field.split("."):
            actual = actual.get(part, None) if isinstance(actual, dict) else None
        if actual != expected:
            print(f"FAIL  {name}: {field} 期望 {expected!r}，实际 {actual!r}")
            raise SystemExit(1)
        print(f"PASS  {name} -> {expected!r}")


def wait_until_ready(port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            status, _ = request("GET", "/health")
            if status == 200:
                return True
        except (urllib.error.URLError, ConnectionError):
            pass
        time.sleep(0.25)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="TaskFlow HTTP 契约校验")
    parser.add_argument("--port", type=int, default=8137, help="服务端口，默认 8137")
    args = parser.parse_args()

    global BASE
    BASE = f"http://127.0.0.1:{args.port}"

    env = build_env()
    log_path = Path(tempfile.gettempdir()) / "taskflow-contract-server.log"
    log_file = open(log_path, "w", encoding="utf-8")

    print(f"启动服务: python -m taskflow --storage memory serve --port {args.port}")
    proc = subprocess.Popen(
        [sys.executable, "-m", "taskflow", "--storage", "memory", "serve", "--port", str(args.port)],
        cwd=str(ROOT),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
    )

    try:
        if not wait_until_ready(args.port):
            print(f"服务未在 15 秒内就绪（端口 {args.port} 可能被占用）")
            log_file.flush()
            print("--- 服务端输出 ---")
            print(log_path.read_text(encoding="utf-8", errors="replace")[-2000:])
            return 1

        checker = Checker()

        # 1. 健康检查
        checker.expect("健康检查 200", 200, "GET", "/health")

        # 2. 用户：创建 / 冲突 / 校验失败
        created = checker.expect(
            "创建用户 201", 201, "POST", "/api/users",
            {"name": "Alice", "email": "alice@example.com"},
        )
        alice_id = created["data"]["id"]

        conflict = checker.expect(
            "重复邮箱 409", 409, "POST", "/api/users",
            {"name": "Alice2", "email": "alice@example.com"},
        )
        checker.expect_code("冲突错误码 conflict", conflict, "error.code", "conflict")

        checker.expect("缺少必填字段 400", 400, "POST", "/api/users", {"name": "NoMail"})

        # 3. 任务：创建 / 详情
        task = checker.expect(
            "创建任务 201", 201, "POST", "/api/tasks",
            {"title": "修复登录接口 500 错误", "priority": "high", "assignee_id": alice_id, "due_at": "+3d"},
        )
        task_id = task["data"]["id"]

        checker.expect("任务详情 200", 200, "GET", f"/api/tasks/{task_id}")

        # 4. 协议级错误：404 / 405 / 409
        checker.expect("未知路由 404", 404, "GET", "/api/unknown")

        wrong_method = checker.expect("PUT 不被支持 405", 405, "PUT", "/api/tasks")
        checker.expect_code("405 错误码", wrong_method, "error.code", "method_not_allowed")
        checker.expect_code("405 允许方法", wrong_method, "error.details.allowed", ["GET", "POST"])

        bad_transition = checker.expect(
            "非法流转 409", 409, "POST", f"/api/tasks/{task_id}/status", {"status": "done"},
        )
        checker.expect_code("409 错误码", bad_transition, "error.code", "invalid_transition")

        # 5. 合法流转 / 统计
        moved = checker.expect(
            "合法流转 200", 200, "POST", f"/api/tasks/{task_id}/status", {"status": "todo"},
        )
        checker.expect_code("状态已更新", moved, "data.status", "todo")

        overview = checker.expect("统计概览 200", 200, "GET", "/api/stats/overview")
        checker.expect_code("统计任务总数", overview, "data.total", 1)

        # 6. 删除：204 / 再查 404 / 重复删 404
        checker.expect("删除任务 204", 204, "DELETE", f"/api/tasks/{task_id}")
        checker.expect("删除后查询 404", 404, "GET", f"/api/tasks/{task_id}")
        checker.expect("重复删除 404", 404, "DELETE", f"/api/tasks/{task_id}")

        print(f"\n契约校验通过：{len(checker.results)} 项断言")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log_file.close()
        print(f"服务已关闭（pid={proc.pid}）")


if __name__ == "__main__":
    sys.exit(main())
