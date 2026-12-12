# 06 数据模型与API

## 1. 实体关系

```mermaid
erDiagram
    USER ||--o{ TASK : "assignee_id 指派"
    USER ||--o{ COMMENT : "author_id 撰写"
    TASK ||--o{ COMMENT : "task_id 拥有"

    USER {
        string id PK
        string name
        string email UK
        string role
        datetime created_at
    }
    TASK {
        string id PK
        string title
        string description
        string status
        string priority
        string assignee_id FK
        array tags
        datetime due_at
        datetime created_at
        datetime updated_at
        datetime completed_at
    }
    COMMENT {
        string id PK
        string task_id FK
        string author_id FK
        string content
        datetime created_at
    }
```

关系约束由**服务层**保证（不是数据库外键）：

| 关系 | 约束 | 违反时 |
| --- | --- | --- |
| `Task.assignee_id → User.id` | 创建/更新/指派时校验存在 | 400 `validation_error`（`field=assignee_id`） |
| `Comment.task_id → Task.id` | 添加评论时校验任务存在 | 404 `not_found` |
| `Comment.author_id → User.id` | 添加评论时校验作者存在 | 400 `validation_error`（`field=author_id`） |
| `User.email` | 全局唯一、统一小写 | 409 `conflict` |
| 删除 `Task` | 级联删除其全部 `Comment` | — |

## 2. 字段字典

### 2.1 Task

| 字段 | 类型 | 必填 | 约束 | 示例 |
| --- | --- | --- | --- | --- |
| `id` | string | 服务端生成 | `task_` + 12 位十六进制 | `task_9f2c1ab34de5` |
| `title` | string | 是 | 去空格后 1–200 字符 | `修复登录接口` |
| `description` | string | 否 | 默认 `""` | `偶发 500` |
| `status` | enum | 否 | 默认 `backlog`，见状态机 | `in_progress` |
| `priority` | enum | 否 | `low`/`normal`/`high`/`urgent`，默认 `normal` | `high` |
| `assignee_id` | string \| null | 否 | 必须是已存在的用户 ID | `usr_1a2b3c4d5e6f` |
| `tags` | string[] | 否 | 去重、最多 10 个、每个 ≤24 字符 | `["bug","login"]` |
| `due_at` | datetime \| null | 否 | ISO-8601 或相对表达式，存 UTC | `2026-12-15T09:00:00Z` |
| `created_at` | datetime | 服务端生成 | UTC | — |
| `updated_at` | datetime | 服务端生成 | 每次写操作刷新 | — |
| `completed_at` | datetime \| null | 服务端生成 | 仅 `done` 时有值 | — |

### 2.2 User

| 字段 | 类型 | 约束 | 示例 |
| --- | --- | --- | --- |
| `id` | string | `usr_` + 12 位 | `usr_1a2b3c4d5e6f` |
| `name` | string | 去空格后非空 | `Alice` |
| `email` | string | 含 `@`、统一小写、唯一 | `alice@example.com` |
| `role` | enum | `admin` / `member`，默认 `member` | `member` |
| `created_at` | datetime | UTC | — |

### 2.3 Comment

| 字段 | 类型 | 约束 | 示例 |
| --- | --- | --- | --- |
| `id` | string | `cmt_` + 12 位 | `cmt_77aa01bc23de` |
| `task_id` | string | 任务必须存在 | `task_9f2c1ab34de5` |
| `author_id` | string | 用户必须存在 | `usr_1a2b3c4d5e6f` |
| `content` | string | 去空格后非空 | `已定位到问题` |
| `created_at` | datetime | UTC | — |

## 3. 持久化格式（`data/*.json`）

每个文件是**实体字典数组**，人类可读、可直接用编辑器查看与备份。
写入是「全量覆盖 + 原子替换」，因此文件永远是完整快照。

`data/tasks.json`：

```json
[
  {
    "id": "task_9f2c1ab34de5",
    "title": "修复登录接口",
    "description": "偶发 500",
    "status": "in_progress",
    "priority": "high",
    "assignee_id": "usr_1a2b3c4d5e6f",
    "tags": ["bug", "login"],
    "due_at": "2026-12-15T09:00:00Z",
    "created_at": "2026-12-12T02:30:11.123456Z",
    "updated_at": "2026-12-12T06:10:00.500000Z",
    "completed_at": null
  }
]
```

`data/users.json`：

```json
[
  {
    "id": "usr_1a2b3c4d5e6f",
    "name": "Alice",
    "email": "alice@example.com",
    "role": "member",
    "created_at": "2026-12-12T02:20:00Z"
  }
]
```

`data/comments.json`：

```json
[
  {
    "id": "cmt_77aa01bc23de",
    "task_id": "task_9f2c1ab34de5",
    "author_id": "usr_1a2b3c4d5e6f",
    "content": "已定位到问题",
    "created_at": "2026-12-12T06:12:30Z"
  }
]
```

> 启动时若文件不存在，视为空集合；文件损坏（非数组 / 非法 JSON）会抛
> `StorageError`（503），不会静默丢数据。

## 4. REST 端点清单

基础约定：

| 项 | 约定 |
| --- | --- |
| 基础路径 | 无前缀（`/api/...`） |
| 请求体 | `application/json`，必须是 JSON 对象 |
| 响应体 | `application/json; charset=utf-8` |
| 列表响应 | `{"items": [...], "count": n, ...}` |
| 单资源响应 | `{"data": {...}}` |
| 创建成功 | `201 Created` |
| 删除成功 | `204 No Content`（无响应体） |
| 错误响应 | `{"error": {"code", "message", "details"?}}` |

| # | 方法 | 路径 | 说明 | 成功码 |
| --- | --- | --- | --- | --- |
| 1 | GET | `/health` | 健康检查 | 200 |
| 2 | GET | `/api/users` | 用户列表（按创建时间升序） | 200 |
| 3 | POST | `/api/users` | 注册用户（`name`、`email` 必填，`role` 可选） | 201 |
| 4 | GET | `/api/users/{user_id}` | 用户详情 | 200 |
| 5 | GET | `/api/tasks` | 任务列表（支持过滤/排序/分页） | 200 |
| 6 | POST | `/api/tasks` | 创建任务（`title` 必填） | 201 |
| 7 | GET | `/api/tasks/{task_id}` | 任务详情 | 200 |
| 8 | PATCH | `/api/tasks/{task_id}` | 局部更新（白名单字段） | 200 |
| 9 | DELETE | `/api/tasks/{task_id}` | 删除任务（级联删除评论） | 204 |
| 10 | POST | `/api/tasks/{task_id}/status` | 状态流转（`status` 必填） | 200 |
| 11 | GET | `/api/tasks/{task_id}/comments` | 评论列表（按时间升序） | 200 |
| 12 | POST | `/api/tasks/{task_id}/comments` | 添加评论（`author_id`、`content` 必填） | 201 |
| 13 | GET | `/api/stats/overview` | 全局统计概览 | 200 |
| 14 | GET | `/api/stats/workload` | 成员负载 | 200 |

### 4.1 `GET /api/tasks` 查询参数

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `status` | 逗号分隔 | 全部 | 如 `todo,in_progress` |
| `priority` | 逗号分隔 | 全部 | 如 `high,urgent` |
| `assignee_id` | string | 全部 | 传 `none` 表示未指派 |
| `tag` | string | 全部 | 精确匹配单个标签 |
| `q` | string | 无 | 标题/描述关键字（不区分大小写） |
| `overdue` | `1/true/yes/on` | false | 仅返回逾期任务 |
| `sort` | enum | `priority` | `priority` / `due_at` / `created_at` / `updated_at` |
| `limit` | int | 50 | 上限 100，超限自动裁剪；<1 时按 1 处理 |
| `offset` | int | 0 | 负数按 0 处理 |

### 4.2 错误码总表

| HTTP | `code` | 典型触发 |
| --- | --- | --- |
| 400 | `validation_error` | 标题为空/超长、优先级非法、`due_at` 无法解析、指派人不存在、`limit` 非整数、PATCH 含非白名单字段、请求体非 JSON 对象 |
| 404 | `not_found` | 任务/用户不存在、路由不存在 |
| 405 | `method_not_allowed` | 路径存在但方法不支持（响应 `details.allowed` 给出允许方法） |
| 409 | `conflict` | 主键重复、邮箱重复 |
| 409 | `invalid_transition` | 非法状态流转（`details.current/target/allowed`） |
| 500 | `internal_error` | 未预期异常（不返回堆栈） |
| 503 | `storage_error` | JSON 快照读写失败 |

## 5. 请求响应示例

### 5.1 创建用户

```bash
curl.exe -X POST http://127.0.0.1:8080/api/users ^
  -H "Content-Type: application/json" ^
  -d "{\"name\":\"Alice\",\"email\":\"alice@example.com\"}"
```

```json
{
  "data": {
    "id": "usr_1a2b3c4d5e6f",
    "name": "Alice",
    "email": "alice@example.com",
    "role": "member",
    "created_at": "2026-12-12T02:20:00.123456Z"
  }
}
```

### 5.2 创建任务（相对截止时间）

```bash
curl.exe -X POST http://127.0.0.1:8080/api/tasks ^
  -H "Content-Type: application/json" ^
  -d "{\"title\":\"修复登录接口\",\"priority\":\"high\",\"assignee_id\":\"usr_1a2b3c4d5e6f\",\"due_at\":\"+3d\",\"tags\":[\"bug\"]}"
```

```json
{"data": {"id": "task_9f2c1ab34de5", "title": "修复登录接口", "description": "",
  "status": "backlog", "priority": "high", "assignee_id": "usr_1a2b3c4d5e6f",
  "tags": ["bug"], "due_at": "2026-12-15T02:20:00.123456Z",
  "created_at": "2026-12-12T02:20:00.123456Z",
  "updated_at": "2026-12-12T02:20:00.123456Z", "completed_at": null}}
```

### 5.3 查询任务列表

```bash
curl.exe "http://127.0.0.1:8080/api/tasks?status=backlog,todo&priority=high&sort=due_at&limit=20"
```

```json
{
  "items": [
    {"id": "task_9f2c1ab34de5", "title": "修复登录接口", "status": "backlog", "priority": "high", "...": "..."}
  ],
  "limit": 20,
  "offset": 0,
  "count": 1
}
```

### 5.4 局部更新

```bash
curl.exe -X PATCH http://127.0.0.1:8080/api/tasks/task_9f2c1ab34de5 ^
  -H "Content-Type: application/json" ^
  -d "{\"priority\":\"urgent\",\"assignee_id\":null}"
```

允许字段：`title`、`description`、`priority`、`assignee_id`、`due_at`、`tags`。
任何其他字段（例如 `status`）都会返回 400——状态必须走 `POST /status`。

### 5.5 状态流转

```bash
curl.exe -X POST http://127.0.0.1:8080/api/tasks/task_9f2c1ab34de5/status ^
  -H "Content-Type: application/json" -d "{\"status\":\"todo\"}"
```

非法流转响应（409）：

```json
{
  "error": {
    "code": "invalid_transition",
    "message": "任务不能从 backlog 流转到 done",
    "details": {"current": "backlog", "target": "done", "allowed": ["cancelled", "todo"]}
  }
}
```

### 5.6 添加评论

```bash
curl.exe -X POST http://127.0.0.1:8080/api/tasks/task_9f2c1ab34de5/comments ^
  -H "Content-Type: application/json" ^
  -d "{\"author_id\":\"usr_1a2b3c4d5e6f\",\"content\":\"已定位到问题\"}"
```

### 5.7 统计概览

```bash
curl.exe http://127.0.0.1:8080/api/stats/overview
```

```json
{
  "data": {
    "total": 12,
    "open": 7,
    "by_status": {"backlog": 3, "todo": 2, "in_progress": 2, "review": 0, "done": 4, "cancelled": 1},
    "by_priority": {"low": 2, "normal": 6, "high": 3, "urgent": 1},
    "overdue": 2,
    "completion_rate": 0.3333,
    "avg_lead_time_hours": 18.75,
    "generated_at": "2026-12-12T08:00:00Z"
  }
}
```

### 5.8 成员负载

```json
{
  "items": [
    {"assignee_id": "usr_1a2b3c4d5e6f", "name": "Alice", "open_tasks": 4, "overdue_tasks": 1},
    {"assignee_id": "usr_2b3c4d5e6f70", "name": "Bob", "open_tasks": 1, "overdue_tasks": 0},
    {"assignee_id": null, "name": "(未指派)", "open_tasks": 2, "overdue_tasks": 1}
  ]
}
```

### 5.9 删除任务

```bash
curl.exe -i -X DELETE http://127.0.0.1:8080/api/tasks/task_9f2c1ab34de5
# HTTP/1.1 204 No Content
```

## 6. 兼容性说明

| 场景 | 行为 |
| --- | --- |
| 请求体不是 JSON 对象（如数组） | 400 `validation_error`「请求体必须是 JSON 对象」 |
| 请求体超过 1 MB | 400 `validation_error`「请求体过大」 |
| 路径结尾多一个 `/` | 正常匹配（路由正则允许 `/?`） |
| 使用未注册的方法（如 `PUT`、`TRACE`） | 返回 405 而非 501：请求处理器把未显式实现的方法也交给路由器 |
| `HEAD` 请求 | 正常计算响应与 `Content-Length`，但省略正文（符合 HTTP/1.1） |
| 查询参数重复出现 | 取最后一个值 |
| 未知状态/优先级字符串 | 400，`details.field` 指出字段 |
| 旧快照缺字段 | `from_dict` 使用默认值，不影响加载 |

## 7. 命令行与 API 的能力映射

| 能力 | REST | CLI |
| --- | --- | --- |
| 创建任务 | `POST /api/tasks` | `task add` |
| 列表/过滤 | `GET /api/tasks` | `task list` |
| 详情 | `GET /api/tasks/{id}` | `task show` |
| 局部更新 | `PATCH /api/tasks/{id}` | `task assign`（仅指派） |
| 状态流转 | `POST /api/tasks/{id}/status` | `task status` |
| 评论 | `GET/POST /api/tasks/{id}/comments` | `task comment` / `task comments` |
| 删除 | `DELETE /api/tasks/{id}` | `task delete` |
| 用户 | `GET/POST /api/users` | `user add` / `user list` |
| 统计 | `GET /api/stats/*` | `stats` / `stats --workload` |
