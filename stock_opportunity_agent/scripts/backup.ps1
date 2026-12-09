# Dumps the database (and the trained model file) into backups\.
. "$PSScriptRoot\common.ps1"
$envMap = Read-EnvFile (Join-Path $Root ".env")
if ($envMap.Count -eq 0) { Write-Err "No .env found. Run Install.bat first."; exit 1 }
if (-not (Ensure-MysqlRunning $envMap)) { Write-Err "MySQL is not running. Start it in the XAMPP Control Panel."; exit 2 }
$bin = Find-MysqlBin $envMap
$dump = if ($bin) { Join-Path $bin "mysqldump.exe" } else { $null }
if (-not $dump -or -not (Test-Path $dump)) {
    $cmd = Get-Command mysqldump.exe -ErrorAction SilentlyContinue
    if ($cmd) { $dump = $cmd.Source } else { Write-Err "mysqldump.exe was not found."; exit 3 }
}
$dir = Join-Path $Root "backups"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$file = Join-Path $dir "stock_agent_$stamp.sql"
$cnf = Write-MysqlClientFile $envMap
try {
    & $dump "--defaults-extra-file=$cnf" --single-transaction --routines --default-character-set=utf8mb4 "--result-file=$file" (Get-Setting $envMap "DB_NAME" "stock_agent")
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $file)) { Write-Err "Backup failed."; exit 4 }
} finally { Remove-Item $cnf -ErrorAction SilentlyContinue }
$model = Join-Path $Root "data\models\profit_probability.joblib"
if (Test-Path $model) { Copy-Item $model (Join-Path $dir "stock_agent_$stamp.model.joblib") }
Write-Ok "Backup saved: $file"
exit 0
