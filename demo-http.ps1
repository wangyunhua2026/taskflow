<#
.SYNOPSIS
    TaskFlow 端到端 HTTP 演示脚本。

.DESCRIPTION
    自动启动本地服务（默认内存存储，不落盘），然后按 REST 顺序调用全部端点，
    并逐条断言 HTTP 状态码（201 创建 / 204 删除 / 400 参数 / 404 不存在 / 405 方法 / 409 冲突）。
    结束时输出校验汇总表，并关闭服务进程。

    适合用来演示「接口契约」与「错误码语义」，与 demo.ps1（CLI 视角）互补。

.PARAMETER Port
    服务监听端口，默认 8137（避开默认的 8080）。

.PARAMETER Storage
    json 或 memory，默认 memory（演示不产生数据文件）。

.PARAMETER DataDir
    storage=json 时的数据目录，默认 demo_http_data。

.PARAMETER Python
    手动指定 python.exe 路径（默认自动探测）。

.PARAMETER KeepRunning
    演示结束后不关闭服务，便于用浏览器/curl 继续手工试。

.PARAMETER SkipTests
    跳过「先跑单元测试」这一前置门槛。默认会先跑 unittest，未通过则直接中止。

.EXAMPLE
    .\demo-http.ps1

.EXAMPLE
    .\demo-http.ps1 -Storage json -DataDir demo_http_data -Port 9000
#>
[CmdletBinding()]
param(
    [int]$Port = 8137,
    [ValidateSet("json", "memory")]
    [string]$Storage = "memory",
    [string]$DataDir = "demo_http_data",
    [string]$Python = "",
    [switch]$KeepRunning,
    [switch]$SkipTests
)

$ErrorActionPreference = "Continue"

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

# 英文版 Windows 的控制台代码页为 cp437，Python 输出中文会抛 UnicodeEncodeError
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

function Resolve-Python {
    param([string]$Explicit)

    $candidates = @()
    if ($Explicit) { $candidates += $Explicit }
    foreach ($version in @("313", "312", "311", "310")) {
        $candidates += (Join-Path $env:LOCALAPPDATA "Programs\Python\Python$version\python.exe")
    }
    $onPath = Get-Command python -ErrorAction SilentlyContinue
    if ($onPath) { $candidates += $onPath.Source }

    foreach ($exe in $candidates) {
        if (-not $exe -or -not (Test-Path $exe)) { continue }
        $version = & $exe -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $version) { continue }
        $major, $minor = $version.Trim().Split(".")
        if ([int]$major -gt 3 -or ([int]$major -eq 3 -and [int]$minor -ge 10)) { return $exe }
    }
    return $null
}

$script:pythonExe = Resolve-Python -Explicit $Python
if (-not $script:pythonExe) {
    Write-Host "未找到 Python 3.10+。请先执行：" -ForegroundColor Red
    Write-Host "  winget install --id Python.Python.3.12 -e --scope user"
    exit 1
}

& $script:pythonExe -c "import taskflow" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "无法导入 taskflow 包，请确认脚本位于仓库根目录，或先执行 pip install -e ." -ForegroundColor Red
    exit 1
}

$script:baseUrl = "http://127.0.0.1:$Port"
$script:checks  = @()
$script:server  = $null

# ---------------------------------------------------------------- 输出辅助
function Show-Step {
    param([string]$Title)
    Write-Host ""
    Write-Host ("-" * 74) -ForegroundColor DarkGray
    Write-Host ("  " + $Title) -ForegroundColor Cyan
    Write-Host ("-" * 74) -ForegroundColor DarkGray
}

function Format-Body {
    param([string]$Text, [int]$MaxLength = 160)
    if (-not $Text) { return "(无响应体)" }
    $flat = ($Text -replace "\s+", " ").Trim()
    if ($flat.Length -gt $MaxLength) { return $flat.Substring(0, $MaxLength) + " ..." }
    return $flat
}

# ---------------------------------------------------------------- HTTP 调用
# 统一处理 2xx 与 4xx/5xx：后者会抛异常，需要从异常里取状态码与响应体。
function Call-Api {
    param(
        [string]$Method,
        [string]$Path,
        $Body = $null
    )

    $params = @{
        Method         = $Method
        Uri            = "$script:baseUrl$Path"
        UseBasicParsing = $true
        TimeoutSec     = 10
    }
    if ($null -ne $Body) {
        $json = if ($Body -is [string]) { $Body } else { $Body | ConvertTo-Json -Depth 6 -Compress }
        $params.Body = [System.Text.Encoding]::UTF8.GetBytes($json)
        $params.ContentType = "application/json; charset=utf-8"
    }

    try {
        $response = Invoke-WebRequest @params
        return [pscustomobject]@{ Status = [int]$response.StatusCode; Body = $response.Content }
    } catch {
        $webResponse = $_.Exception.Response
        $content = ""
        # PowerShell 5.1 会把错误响应体放在 ErrorDetails.Message 里
        if ($_.ErrorDetails -and $_.ErrorDetails.Message) {
            $content = $_.ErrorDetails.Message
        } elseif ($null -ne $webResponse) {
            $stream = $webResponse.GetResponseStream()
            if ($null -ne $stream) {
                $reader = New-Object System.IO.StreamReader($stream, [System.Text.Encoding]::UTF8)
                $content = $reader.ReadToEnd()
                $reader.Close()
            }
        }
        if ($null -eq $webResponse) { throw }
        return [pscustomobject]@{ Status = [int]$webResponse.StatusCode; Body = $content }
    }
}

# 调用 + 断言 + 记录 + 打印。
# 默认不向管道输出对象（否则脚本结束时会冒出一张 Status/Body 表格）；
# 需要拿到响应体时显式加 -PassThru。
function Show-Api {
    param(
        [string]$Name,
        [string]$Method,
        [string]$Path,
        $Body = $null,
        [int]$Expect = 200,
        [switch]$PassThru
    )

    $result = Call-Api -Method $Method -Path $Path -Body $Body
    $passed = ($result.Status -eq $Expect)
    $script:checks += [pscustomobject]@{
        场景   = $Name
        请求   = ("{0} {1}" -f $Method, $Path)
        期望   = $Expect
        实际   = $result.Status
        结果   = $(if ($passed) { "通过" } else { "失败" })
    }

    $color = if ($passed) { "Green" } else { "Red" }
    Write-Host ("  [{0}] {1,-34} {2,-6} {3,-40} -> {4} (期望 {5})" -f `
        $(if ($passed) { "OK" } else { "!!" }), $Name, $Method, $Path, $result.Status, $Expect) -ForegroundColor $color
    Write-Host ("       " + (Format-Body $result.Body)) -ForegroundColor DarkGray
    if ($PassThru) { return $result }
}

function Get-JsonField {
    param([string]$Text, [string]$Field)
    try { return ($Text | ConvertFrom-Json).$Field } catch { return $null }
}

# 前置门槛：先跑单元测试，未通过则不启动服务。
# 输出重定向到临时文件再读取，避免 PowerShell 5 把 stderr 包装成 ErrorRecord 干扰解析。
function Invoke-UnitTests {
    Write-Host "  运行单元测试（python -m unittest discover -s tests）..." -ForegroundColor DarkGray

    $outFile = Join-Path $env:TEMP "taskflow-unittest.out.log"
    $errFile = Join-Path $env:TEMP "taskflow-unittest.err.log"
    Remove-Item $outFile, $errFile -ErrorAction SilentlyContinue

    & $script:pythonExe -m unittest discover -s tests 1> $outFile 2> $errFile
    $code = $LASTEXITCODE

    $text = @()
    if (Test-Path $errFile) { $text += (Get-Content $errFile -Raw -Encoding UTF8) }
    if (Test-Path $outFile) { $text += (Get-Content $outFile -Raw -Encoding UTF8) }
    $joined = ($text -join "`n")

    $ranLine = ($joined -split "`n" | Where-Object { $_ -match "Ran \d+ tests?" } | Select-Object -First 1)
    if (-not $ranLine) { $ranLine = "(未解析到用例统计)" }

    if ($code -eq 0) {
        Write-Host ("  [OK] " + $ranLine.Trim()) -ForegroundColor Green
        return $true
    }

    Write-Host ("  [!!] 单元测试未通过，已中止 HTTP 演示（" + $ranLine.Trim() + "）") -ForegroundColor Red
    ($joined -split "`n" | Select-Object -Last 30) | ForEach-Object {
        if ($_.Trim()) { Write-Host "    $_" -ForegroundColor DarkRed }
    }
    Write-Host "  修复后重跑；如只想看 HTTP 演示，可加 -SkipTests" -ForegroundColor Yellow
    return $false
}

# ---------------------------------------------------------------- 启动服务
$logOut = Join-Path $env:TEMP "taskflow-http-demo.out.log"
$logErr = Join-Path $env:TEMP "taskflow-http-demo.err.log"
Remove-Item $logOut, $logErr -ErrorAction SilentlyContinue

$serverArgs = @("-m", "taskflow", "--storage", $Storage, "serve", "--port", "$Port")
if ($Storage -eq "json") { $serverArgs = @("-m", "taskflow", "--storage", "json", "--data-dir", $DataDir, "serve", "--port", "$Port") }

Write-Host ""
Write-Host "TaskFlow HTTP 端到端演示" -ForegroundColor White
Write-Host "  解释器  : $script:pythonExe"
Write-Host "  服务地址: $script:baseUrl"
Write-Host "  存储后端: $Storage"
if ($Storage -eq "json") { Write-Host "  数据目录: $(Join-Path $repoRoot $DataDir)" }

# ---------------------------------------------------------------- 前置门槛
Show-Step "第 0 步  前置门槛：单元测试"
if ($SkipTests) {
    Write-Host "  已跳过单元测试（-SkipTests）" -ForegroundColor Yellow
} elseif (-not (Invoke-UnitTests)) {
    exit 1
}

try {
    $script:server = Start-Process -FilePath $script:pythonExe -ArgumentList $serverArgs `
        -PassThru -WindowStyle Hidden -RedirectStandardOutput $logOut -RedirectStandardError $logErr

    # 轮询健康检查，最多等待 15 秒
    $healthy = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Milliseconds 500
        if ($script:server.HasExited) { break }
        try {
            $probe = Invoke-WebRequest -Uri "$script:baseUrl/health" -UseBasicParsing -TimeoutSec 2
            if ([int]$probe.StatusCode -eq 200) { $healthy = $true; break }
        } catch {
            # 尚未就绪，继续等待
        }
    }

    if (-not $healthy) {
        Write-Host "服务启动失败（端口 $Port 可能被占用）。" -ForegroundColor Red
        if (Test-Path $logErr) {
            Write-Host "服务端错误输出：" -ForegroundColor Red
            Get-Content $logErr -Encoding UTF8 | ForEach-Object { Write-Host "  $_" -ForegroundColor DarkRed }
        }
        Write-Host "提示：换端口重试，例如 .\demo-http.ps1 -Port 8188" -ForegroundColor Yellow
        exit 1
    }

    # ============================================================ 1 健康检查
    Show-Step "1. 健康检查"
    Show-Api -Name "服务存活" -Method "GET" -Path "/health" -Expect 200

    # ============================================================ 2 用户
    Show-Step "2. 用户：创建（201）/ 重复邮箱（409）/ 缺字段（400）/ 详情（200）"
    $aliceResp = Show-Api -Name "创建 Alice" -Method "POST" -Path "/api/users" `
        -Body @{ name = "Alice"; email = "alice@example.com" } -Expect 201 -PassThru
    $bobResp = Show-Api -Name "创建 Bob(admin)" -Method "POST" -Path "/api/users" `
        -Body @{ name = "Bob"; email = "bob@example.com"; role = "admin" } -Expect 201 -PassThru
    $aliceId = Get-JsonField $aliceResp.Body "data" | ForEach-Object { $_.id }
    $bobId = Get-JsonField $bobResp.Body "data" | ForEach-Object { $_.id }

    Show-Api -Name "重复邮箱" -Method "POST" -Path "/api/users" `
        -Body @{ name = "Alice2"; email = "alice@example.com" } -Expect 409
    Show-Api -Name "缺少 email" -Method "POST" -Path "/api/users" `
        -Body @{ name = "NoMail" } -Expect 400
    Show-Api -Name "用户详情" -Method "GET" -Path "/api/users/$aliceId" -Expect 200
    Show-Api -Name "用户列表" -Method "GET" -Path "/api/users" -Expect 200

    # ============================================================ 3 任务
    Show-Step "3. 任务：创建（201）/ 详情（200）/ 局部更新（200）/ 非法字段（400）"
    $taskResp = Show-Api -Name "创建任务(high,+3d)" -Method "POST" -Path "/api/tasks" `
        -Body @{ title = "修复登录接口 500 错误"; priority = "high"; assignee_id = $aliceId; due_at = "+3d"; tags = @("bug", "login") } -Expect 201 -PassThru
    $taskId = Get-JsonField $taskResp.Body "data" | ForEach-Object { $_.id }

    Show-Api -Name "创建逾期任务" -Method "POST" -Path "/api/tasks" `
        -Body @{ title = "线上告警排查"; priority = "urgent"; due_at = "-1d" } -Expect 201

    Show-Api -Name "任务详情" -Method "GET" -Path "/api/tasks/$taskId" -Expect 200
    Show-Api -Name "PATCH 标题/优先级" -Method "PATCH" -Path "/api/tasks/$taskId" `
        -Body @{ title = "修复登录接口 500（已定位）"; priority = "urgent" } -Expect 200
    Show-Api -Name "PATCH 非法字段 status" -Method "PATCH" -Path "/api/tasks/$taskId" `
        -Body @{ status = "done" } -Expect 400

    # ============================================================ 4 查询
    Show-Step "4. 查询：过滤 / 排序 / 分页 / 逾期"
    Show-Api -Name "按优先级过滤" -Method "GET" -Path "/api/tasks?priority=high,urgent&sort=due_at" -Expect 200
    Show-Api -Name "只看逾期" -Method "GET" -Path "/api/tasks?overdue=1" -Expect 200
    Show-Api -Name "关键字 + 分页" -Method "GET" -Path "/api/tasks?q=登录&limit=1&offset=0" -Expect 200

    # ============================================================ 5 状态流转
    Show-Step "5. 状态流转：合法（200）/ 非法（409）"
    Show-Api -Name "backlog -> todo" -Method "POST" -Path "/api/tasks/$taskId/status" `
        -Body @{ status = "todo" } -Expect 200
    Show-Api -Name "todo -> in_progress" -Method "POST" -Path "/api/tasks/$taskId/status" `
        -Body @{ status = "in_progress" } -Expect 200
    Show-Api -Name "跳过 review 直接 done" -Method "POST" -Path "/api/tasks/$taskId/status" `
        -Body @{ status = "done" } -Expect 409
    Show-Api -Name "非法状态值 archived" -Method "POST" -Path "/api/tasks/$taskId/status" `
        -Body @{ status = "archived" } -Expect 400

    # ============================================================ 6 评论
    Show-Step "6. 评论：创建（201）/ 列表（200）/ 作者不存在（400）"
    Show-Api -Name "添加评论" -Method "POST" -Path "/api/tasks/$taskId/comments" `
        -Body @{ author_id = $aliceId; content = "已定位到是 token 过期未刷新" } -Expect 201
    Show-Api -Name "评论列表" -Method "GET" -Path "/api/tasks/$taskId/comments" -Expect 200
    Show-Api -Name "作者不存在" -Method "POST" -Path "/api/tasks/$taskId/comments" `
        -Body @{ author_id = "usr_missing"; content = "hi" } -Expect 400

    # ============================================================ 7 统计
    Show-Step "7. 统计"
    Show-Api -Name "概览" -Method "GET" -Path "/api/stats/overview" -Expect 200
    Show-Api -Name "成员负载" -Method "GET" -Path "/api/stats/workload" -Expect 200

    # ============================================================ 8 协议级错误
    Show-Step "8. 协议级错误：404 路由 / 405 方法 / 400 非法 JSON"
    Show-Api -Name "未知路由" -Method "GET" -Path "/api/unknown" -Expect 404
    Show-Api -Name "PUT 不被支持" -Method "PUT" -Path "/api/tasks" -Expect 405
    Show-Api -Name "非法 JSON 体" -Method "POST" -Path "/api/tasks" -Body "not-a-json" -Expect 400

    # ============================================================ 9 删除
    Show-Step "9. 删除：204 / 再查 404"
    Show-Api -Name "删除任务" -Method "DELETE" -Path "/api/tasks/$taskId" -Expect 204
    Show-Api -Name "删除后查询" -Method "GET" -Path "/api/tasks/$taskId" -Expect 404
    Show-Api -Name "删除不存在的任务" -Method "DELETE" -Path "/api/tasks/$taskId" -Expect 404
}
finally {
    if ($null -ne $script:server -and -not $script:server.HasExited) {
        if ($KeepRunning) {
            Write-Host ""
            Write-Host "服务仍在运行（-KeepRunning）：$script:baseUrl  pid=$($script:server.Id)" -ForegroundColor Yellow
            Write-Host "手工收尾：Stop-Process -Id $($script:server.Id)" -ForegroundColor Yellow
        } else {
            Stop-Process -Id $script:server.Id -Force -ErrorAction SilentlyContinue
            Write-Host ""
            Write-Host "服务已关闭（pid=$($script:server.Id)）" -ForegroundColor DarkGray
        }
    }
}

# ---------------------------------------------------------------- 汇总
$passedCount = @($script:checks | Where-Object { $_.结果 -eq "通过" }).Count
$failedList  = @($script:checks | Where-Object { $_.结果 -ne "通过" })

Write-Host ""
Write-Host ("=" * 74) -ForegroundColor Green
Write-Host ("校验汇总：共 {0} 项，通过 {1} 项，失败 {2} 项" -f $script:checks.Count, $passedCount, $failedList.Count) -ForegroundColor Green
Write-Host ("=" * 74) -ForegroundColor Green
$script:checks | Format-Table -Property 场景, 请求, 期望, 实际, 结果 -AutoSize | Out-String -Width 160 | Write-Host

if ($failedList.Count -gt 0) {
    Write-Host "失败项：" -ForegroundColor Red
    $failedList | ForEach-Object { Write-Host ("  - {0}: 期望 {1}，实际 {2}" -f $_.场景, $_.期望, $_.实际) -ForegroundColor Red }
    exit 1
}

Write-Host "全部断言通过。继续手工体验：" -ForegroundColor Green
Write-Host "  .\demo-http.ps1 -KeepRunning      # 保持服务运行"
Write-Host "  curl.exe $script:baseUrl/api/tasks"
exit 0
