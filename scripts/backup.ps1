param(
    [string]$DataDir = (Join-Path (Split-Path -Parent $PSScriptRoot) "data"),
    [string]$OutDir = (Join-Path (Split-Path -Parent $PSScriptRoot) "backups")
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path $DataDir)) {
    Write-Host "数据目录不存在：$DataDir" -ForegroundColor Yellow
    exit 1
}
New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$archive = Join-Path $OutDir "paper2exp-data-$stamp.zip"

# For a consistent SQLite snapshot, stop the API container/process before running this script.
Compress-Archive -Path (Join-Path $DataDir "*") -DestinationPath $archive -CompressionLevel Optimal
Write-Host "备份完成：$archive"
Write-Host "恢复：停止 API，清空 data 目录后解压该 zip 到 data 目录，再启动 API。"
