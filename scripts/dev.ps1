param(
    [int]$ApiPort = 8000,
    [int]$WebPort = 3000
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Host "未找到 .venv。请先按 README 创建虚拟环境并安装依赖。" -ForegroundColor Yellow
    exit 1
}

Start-Process -FilePath "pwsh" -ArgumentList @(
    "-NoExit", "-Command",
    "`$env:PYTHONPATH='$Root\apps\api'; & '$Python' -m uvicorn paper2exp.main:app --host 127.0.0.1 --port $ApiPort --reload"
) -WorkingDirectory (Join-Path $Root "apps\api") | Out-Null

$Web = Join-Path $Root "apps\web"
if (Test-Path (Join-Path $Web "package.json")) {
    Start-Process -FilePath "pwsh" -ArgumentList @(
        "-NoExit", "-Command",
        "`$env:API_INTERNAL_URL='http://127.0.0.1:$ApiPort'; pnpm dev -- -p $WebPort"
    ) -WorkingDirectory $Web | Out-Null
}

Write-Host "API:  http://127.0.0.1:$ApiPort" -ForegroundColor Cyan
Write-Host "Web:  http://127.0.0.1:$WebPort" -ForegroundColor Cyan
Write-Host "演示账号: demo@paper2exp.local / paper2exp"

