# TaskFlow

轻量级任务与工单管理系统：分层架构、零第三方依赖（仅用 Python 3.10+ 标准库），
同时提供 REST API 与命令行两种访问方式。

```
需求池 → 待开始 → 进行中 → 待验收 → 已完成
   └──────────┴───────┴───────┴──→ 已取消（可回到待开始）
```

## 特性

- **状态机约束**：非法流转被拒绝并返回 409，杜绝「跳跃式」改状态；
- **双存储后端**：JSON 文件（默认，原子写）与纯内存，通过配置一行切换；
- **REST API**：标准库 `ThreadingHTTPServer` 实现，无框架依赖；
- **命令行**：任务增删改查、指派、评论、统计一应俱全；
- **可测试性**：路由层与传输层分离，业务层可注入固定时钟。

## 快速开始

```bash
# 1) 让 Python 找到 src 下的包（Windows PowerShell）
$env:PYTHONPATH = "src"

# 2) 启动服务（默认 http://127.0.0.1:8080）
python -m taskflow serve

# 3) 另开一个终端，创建用户与任务
python -m taskflow user add --name Alice --email alice@example.com
python -m taskflow task add "修复登录接口" -p high -a alice@example.com --due +3d -t bug
python -m taskflow task list
python -m taskflow stats
```

也可以安装为命令：`pip install -e .` 之后直接使用 `taskflow`。

### 一键端到端演示

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\demo.ps1 -Reset
```

脚本会自动定位 Python、建用户/任务、走完状态流转、评论、统计、异常与级联删除，共 16 步。

HTTP 版（先跑单元测试作为门槛 → 自动起服务 → 逐条断言 201/204/400/404/405/409 → 自动关服）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\demo-http.ps1
```

加 `-SkipTests` 可跳过测试门槛，只跑接口演示。

### 持续集成

GitHub Actions 工作流见 [`.github/workflows/ci.yml`](.github/workflows/ci.yml)：

| Job | 内容 |
| --- | --- |
| `unit-tests` | Python 3.10–3.13 矩阵跑 `unittest`，并校验 `pip install -e .` 与控制台入口 |
| `http-contract` | `python scripts/http_contract_check.py`（自起服务 + 14 项状态码/错误码断言） |
| `windows-demo` | Windows 上实跑两个 `.ps1` 演示脚本（16 步 CLI + 30 项 HTTP 断言） |
| `build-exe` | 打包 `dist\TaskFlow.exe`、启动冒烟，并作为 `TaskFlow-windows-x64` artifact 上传 |

本地想复现 CI 的核心两步：

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
python scripts/http_contract_check.py
```

## 桌面版（单文件 exe）

给非技术用户准备的免安装版本：自带 Python 与内置网页 UI，双击即用。

```powershell
.\build-exe.ps1 -Clean      # 构建，产物 dist\TaskFlow.exe（约 7.6 MB）
.\dist\TaskFlow.exe         # 双击等价：起服务并打开浏览器
```

数据默认存放在 `%APPDATA%\TaskFlow`；端口、数据目录可用 `--port` / `--data-dir` 覆盖，
`--no-browser` 则只起服务。构建期才需要 PyInstaller，exe 运行时仍是零第三方依赖。

## 目录结构

```
taskflow/
├── demo.ps1                # 端到端 CLI 演示脚本
├── demo-http.ps1           # 端到端 HTTP 演示脚本（含状态码断言）
├── config/default.json     # 默认配置
├── src/taskflow/
│   ├── domain/             # 领域层：模型、枚举、状态机、异常
│   ├── repository/         # 仓储层：内存实现 / JSON 文件实现
│   ├── service/            # 服务层：任务、用户、统计
│   ├── api/                # 接口层：路由、handler、HTTP 服务器
│   ├── cli/                # 命令行层
│   ├── config.py           # 配置加载
│   ├── container.py        # 依赖装配
│   └── utils/              # 时间与主键工具
└── tests/                  # 单元测试（unittest）
```

## 文档

完整设计说明见 [docs/README.md](docs/README.md)。

## 测试

```bash
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```
