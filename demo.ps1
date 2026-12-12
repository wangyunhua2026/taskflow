<#
.SYNOPSIS
    TaskFlow 端到端命令行演示脚本。

.DESCRIPTION
    按「用户 → 任务 → 查询 → 状态流转 → 指派 → 评论 → 统计 → 异常 → 持久化 → 删除」
    的顺序真实调用 CLI（每个命令都是独立进程，因此同时验证了 JSON 持久化）。

    脚本会自动定位 Python 3.10+ 解释器；找不到时会给出安装提示。

.PARAMETER DataDir
    演示数据目录（相对仓库根），默认 demo_data。数据文件为 tasks.json / users.json / comments.json。

.PARAMETER Reset
    开始前清空演示数据目录，保证演示结果可复现。

.PARAMETER Python
    手动指定 python.exe 路径（默认自动探测）。

.EXAMPLE
    .\demo.ps1 -Reset

.EXAMPLE
    .\demo.ps1 -DataDir demo_data2 -Reset -Python "C:\Python312\python.exe"
#>
[CmdletBinding()]
param(
    [string]$DataDir = "demo_data",
    [switch]$Reset,
    [string]$Python = ""
)

$ErrorActionPreference = "Continue"

# ---------------------------------------------------------------- 控制台编码
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {
    # 部分宿主不支持修改编码，忽略即可
}

# ---------------------------------------------------------------- 定位仓库根
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $repoRoot
$env:PYTHONPATH = (Join-Path $repoRoot "src")

# 英文版 Windows（含 GitHub Actions runner）默认控制台代码页是 cp437，
# Python 往重定向的标准输出打印中文会抛 UnicodeEncodeError，这里强制 UTF-8。
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

# ---------------------------------------------------------------- 定位解释器
function Resolve-Python {
    param([string]$Explicit)

    $candidates = @()
    if ($Explicit) { $candidates += $Explicit }

    # 1) 常见 per-user 安装位置（优先级高于 WindowsApps 的商店别名）
    foreach ($version in @("313", "312", "311", "310")) {
        $candidates += (Join-Path $env:LOCALAPPDATA "Programs\Python\Python$version\python.exe")
    }
    # 2) PATH 中的 python
    $onPath = Get-Command python -ErrorAction SilentlyContinue
    if ($onPath) { $candidates += $onPath.Source }

    foreach ($exe in $candidates) {
        if (-not $exe -or -not (Test-Path $exe)) { continue }
        $version = & $exe -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $version) { continue }
        $major, $minor = $version.Trim().Split(".")
        if ([int]$major -gt 3 -or ([int]$major -eq 3 -and [int]$minor -ge 10)) {
            return $exe
        }
    }
    return $null
}

$script:pythonExe = Resolve-Python -Explicit $Python
if (-not $script:pythonExe) {
    Write-Host "未找到 Python 3.10+。请先安装：" -ForegroundColor Red
    Write-Host "  winget install --id Python.Python.3.12 -e --scope user"
    Write-Host "或用 -Python 参数指定解释器路径。"
    exit 1
}

# 确认 taskflow 包可导入，否则给出明确提示
& $script:pythonExe -c "import taskflow" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "无法导入 taskflow 包，请确认脚本位于仓库根目录，或先执行 pip install -e ." -ForegroundColor Red
    Write-Host "当前 PYTHONPATH = $env:PYTHONPATH"
    exit 1
}

# ---------------------------------------------------------------- 辅助函数
$script:dataDir = $DataDir
$script:step = 0

function Show-Step {
    param([string]$Title)
    $script:step++
    Write-Host ""
    Write-Host ("-" * 70) -ForegroundColor DarkGray
    Write-Host (" 第 {0} 步  {1}" -f $script:step, $Title) -ForegroundColor Cyan
    Write-Host ("-" * 70) -ForegroundColor DarkGray
}

# 执行 CLI 并原样输出。
# 注意：必须用数组传参（PowerShell 会把 -p / -t 当成函数参数的前缀匹配而吞掉）。
function Invoke-Tf {
    param([string[]]$TfArgs)
    & $script:pythonExe -m taskflow --data-dir $script:dataDir @TfArgs
}

# 执行 CLI 并以对象形式返回 JSON 结果（用于提取 ID）
function Get-TfJson {
    param([string[]]$TfArgs)
    $raw = (& $script:pythonExe -m taskflow --data-dir $script:dataDir --json @TfArgs) -join "`n"
    if (-not $raw) { throw "命令无输出: $($TfArgs -join ' ')" }
    return $raw | ConvertFrom-Json
}

# 展示预期失败的调用（不应中断脚本）
function Show-ExpectedFailure {
    param(
        [string]$Title,
        [string[]]$TfArgs
    )
    Write-Host "  预期失败：$Title" -ForegroundColor Yellow
    & $script:pythonExe -m taskflow --data-dir $script:dataDir @TfArgs 2>&1 |
        ForEach-Object { Write-Host "    $_" -ForegroundColor DarkYellow }
    Write-Host ("    退出码 = {0}（预期 1）" -f $LASTEXITCODE) -ForegroundColor DarkYellow
}

# 读取磁盘快照（显式指定 UTF-8，避免 PowerShell 5 按 ANSI 解码导致中文乱码）
function Read-Snapshot {
    param([string]$FileName)
    $path = Join-Path $script:dataPath $FileName
    if (-not (Test-Path $path)) { return @() }
    return @(Get-Content $path -Raw -Encoding UTF8 | ConvertFrom-Json)
}

# ---------------------------------------------------------------- 准备数据目录
$script:dataPath = Join-Path $repoRoot $DataDir
if ($Reset -and (Test-Path $script:dataPath)) {
    Remove-Item $script:dataPath -Recurse -Force
    Write-Host "已清空演示数据目录: $DataDir" -ForegroundColor DarkGray
}

Write-Host ""
Write-Host "TaskFlow 端到端 CLI 演示" -ForegroundColor White
Write-Host "  解释器  : $script:pythonExe"
Write-Host "  仓库根  : $repoRoot"
Write-Host "  数据目录: $script:dataPath"

# ================================================================ 1 配置
Show-Step "查看生效配置"
Invoke-Tf @("config")

# ================================================================ 2 用户
Show-Step "注册用户（邮箱唯一，第二个带 admin 角色）"
$alice = Get-TfJson @("user", "add", "--name", "Alice", "--email", "alice@example.com")
$bob   = Get-TfJson @("user", "add", "--name", "Bob", "--email", "bob@example.com", "--role", "admin")
Write-Host "  Alice = $($alice.id)"
Write-Host "  Bob   = $($bob.id)"
Invoke-Tf @("user", "list")

# ================================================================ 3 建任务
Show-Step "创建任务（标签 / 优先级 / 邮箱指派 / 相对截止时间）"
$login = Get-TfJson @("task", "add", "修复登录接口 500 错误", "-p", "high", "-a", "alice@example.com", "--due", "+3d", "-t", "bug", "-t", "login", "-d", "偶发 500，需定位日志")
$docs  = Get-TfJson @("task", "add", "补充接口文档", "-p", "low", "--due", "+7d", "-t", "docs")
$alert = Get-TfJson @("task", "add", "线上告警排查", "-p", "urgent", "-a", $bob.id, "--due=-1d", "-t", "ops")
Write-Host "  登录修复 = $($login.id)"
Write-Host "  接口文档 = $($docs.id)"
Write-Host "  告警排查 = $($alert.id)（截止时间已过期，用于演示逾期）"

# ================================================================ 4 列表
Show-Step "任务列表（默认按优先级降序，逾期项截止时间前有 ! 标记）"
Invoke-Tf @("task", "list")

# ================================================================ 5 逾期
Show-Step "只看逾期任务"
Invoke-Tf @("task", "list", "--overdue")

# ================================================================ 6 组合过滤
Show-Step "组合过滤：状态 + 多优先级 + 按截止时间排序"
Write-Host "  提示：PowerShell 会按逗号拆分参数，多值必须整体作为一项传入" -ForegroundColor DarkGray
Invoke-Tf @("task", "list", "--status", "backlog", "--priority", "high,urgent", "--sort", "due_at")

# ================================================================ 7 状态流转
Show-Step "状态流转：需求池 → 待开始 → 进行中 → 待验收 → 已完成"
foreach ($state in @("todo", "in_progress", "review", "done")) {
    Invoke-Tf @("task", "status", $login.id, $state)
}

# ================================================================ 8 指派
Show-Step "指派任务（邮箱自动解析为 ID）"
Invoke-Tf @("task", "assign", $docs.id, "bob@example.com")

# ================================================================ 9 评论
Show-Step "添加评论并列出"
Invoke-Tf @("task", "comment", $login.id, "--author", "alice@example.com", "--content", "已定位到是 token 过期未刷新")
Invoke-Tf @("task", "comment", $login.id, "--author", "bob@example.com", "--content", "建议补充回归用例")
Invoke-Tf @("task", "comments", $login.id)

# ================================================================ 10 详情
Show-Step "任务详情（含交付周期与评论）"
Invoke-Tf @("task", "show", $login.id)

# ================================================================ 11 异常
Show-Step "异常场景（状态机拒绝 / 外键校验失败 / 参数非法 / 资源不存在）"
Show-ExpectedFailure -Title "backlog 不能直接跳到 done" -TfArgs @("task", "status", $docs.id, "done")
Show-ExpectedFailure -Title "指派人不存在" -TfArgs @("task", "add", "无效指派人", "-a", "nobody@example.com")
Show-ExpectedFailure -Title "优先级非法" -TfArgs @("task", "add", "非法优先级", "-p", "立刻")
Show-ExpectedFailure -Title "任务不存在" -TfArgs @("task", "show", "task_not_exist")

# ================================================================ 12 统计
Show-Step "统计概览"
Invoke-Tf @("stats")

Show-Step "成员负载"
Invoke-Tf @("stats", "--workload")

# ================================================================ 14 JSON
Show-Step "机器可读输出（--json 需放在子命令之前）"
Invoke-Tf @("--json", "task", "list", "--status", "done")

# ================================================================ 15 持久化
Show-Step "持久化验证：直接读取磁盘快照"
Get-ChildItem $script:dataPath -File | ForEach-Object {
    Write-Host ("  {0,-16} {1,6} 字节" -f $_.Name, $_.Length)
}
$tasksOnDisk = Read-Snapshot "tasks.json"
Write-Host ("  磁盘上的任务数 = {0}（每次 CLI 调用都是新进程，说明数据确实落盘）" -f $tasksOnDisk.Count)

# ================================================================ 16 删除
Show-Step "删除任务（级联删除其评论）"
$commentsBefore = (Read-Snapshot "comments.json").Count
Invoke-Tf @("task", "delete", $login.id)
$commentsAfter = (Read-Snapshot "comments.json").Count
Write-Host ("  评论数：删除前 {0} → 删除后 {1}（该任务的评论已随任务级联删除）" -f $commentsBefore, $commentsAfter)
Show-ExpectedFailure -Title "删除后再查详情" -TfArgs @("task", "show", $login.id)

# ================================================================ 收尾
Write-Host ""
Write-Host ("=" * 70) -ForegroundColor Green
Write-Host ("演示结束：共执行 {0} 个步骤" -f $script:step) -ForegroundColor Green
Write-Host ("=" * 70) -ForegroundColor Green
Write-Host "  演示数据: $script:dataPath"
Write-Host "  清空数据: .\demo.ps1 -Reset"
Write-Host "  跑测试  : python -m unittest discover -s tests -v"
Write-Host "  起服务  : python -m taskflow --data-dir $DataDir serve"
exit 0
