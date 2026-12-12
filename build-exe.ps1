# 构建 Windows 单文件 exe（dist\TaskFlow.exe）
#
#   .\build-exe.ps1              # 增量构建
#   .\build-exe.ps1 -Clean       # 先清理 build/ 与 dist/
#
# 说明：PyInstaller 只在「构建期」需要，打出来的 exe 运行时仍是零第三方依赖。
[CmdletBinding()]
param(
    [switch]$Clean,
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $repoRoot

# ---------------------------------------------------------------- 定位解释器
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
        & $exe -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { return $exe }
    }
    return $null
}

$pythonExe = Resolve-Python -Explicit $Python
if (-not $pythonExe) {
    Write-Host "未找到 Python 3.10+，请先安装或使用 -Python 指定路径" -ForegroundColor Red
    exit 1
}
Write-Host "解释器: $pythonExe"

if ($Clean) {
    foreach ($dir in @("build", "dist")) {
        $target = Join-Path $repoRoot $dir
        if (Test-Path $target) {
            Write-Host "清理 $dir"
            Remove-Item -LiteralPath $target -Recurse -Force
        }
    }
}

# ---------------------------------------------------------------- 安装构建依赖
Write-Host "检查 PyInstaller ..."
& $pythonExe -m pip install --quiet --disable-pip-version-check pyinstaller
if ($LASTEXITCODE -ne 0) {
    Write-Host "PyInstaller 安装失败（检查网络或 pip 源）" -ForegroundColor Red
    exit 1
}

# ---------------------------------------------------------------- 打包
$icon = Join-Path $repoRoot "assets\icon.ico"
$iconArgs = @()
if (Test-Path $icon) {
    $iconArgs = @("--icon", $icon)
} else {
    Write-Host "未找到 assets\icon.ico，将使用默认图标" -ForegroundColor Yellow
}

Write-Host "开始打包（单文件，首次约需 1 分钟）..."
& $pythonExe -m PyInstaller `
    --noconfirm `
    --onefile `
    --console `
    --name TaskFlow `
    --paths src `
    --distpath dist `
    --workpath build `
    @iconArgs `
    packaging/entry_desktop.py
if ($LASTEXITCODE -ne 0) {
    Write-Host "打包失败" -ForegroundColor Red
    exit 1
}

$exe = Join-Path $repoRoot "dist\TaskFlow.exe"
if (-not (Test-Path $exe)) {
    Write-Host "未生成 dist\TaskFlow.exe" -ForegroundColor Red
    exit 1
}

$size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Write-Host ""
Write-Host "构建完成: $exe ($size MB)" -ForegroundColor Green
Write-Host "双击即可运行；命令行参数：--port / --data-dir / --no-browser"
