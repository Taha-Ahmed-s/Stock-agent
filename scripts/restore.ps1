# Restores a backup from backups\ into the database (replaces current data).
. "$PSScriptRoot\common.ps1"
$envMap = Read-EnvFile (Join-Path $Root ".env")
if ($envMap.Count -eq 0) { Write-Err "No .env found. Run Install.bat first."; exit 1 }
if (Get-AppState) { Write-Err "The app is running. Run Stop App.bat first."; exit 1 }
if (-not (Ensure-MysqlRunning $envMap)) { Write-Err "MySQL is not running. Start it in the XAMPP Control Panel."; exit 2 }
$files = @(Get-ChildItem (Join-Path $Root "backups\stock_agent_*.sql") -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending)
if ($files.Count -eq 0) { Write-Err "No backups found in the backups folder."; exit 3 }
Write-Host "Available backups (newest first):"
for ($i = 0; $i -lt $files.Count; $i++) { Write-Host ("  [{0}] {1}   {2}" -f ($i + 1), $files[$i].Name, $files[$i].LastWriteTime) }
$pick = Read-Host "Number to restore (Enter = 1, or type Q to cancel)"
if ($pick -match "^[Qq]") { Write-Info "Cancelled."; exit 0 }
if ($pick -eq "") { $pick = "1" }
$n = 0
if (-not [int]::TryParse($pick, [ref]$n) -or $n -lt 1 -or $n -gt $files.Count) { Write-Err "Invalid choice."; exit 3 }
$chosen = $files[$n - 1]
$confirm = Read-Host "This REPLACES the current data with $($chosen.Name). Type YES to continue"
if ($confirm -cne "YES") { Write-Info "Cancelled."; exit 0 }
$bin = Find-MysqlBin $envMap
$client = if ($bin) { Join-Path $bin "mysql.exe" } else { $null }
if (-not $client -or -not (Test-Path $client)) {
    $cmd = Get-Command mysql.exe -ErrorAction SilentlyContinue
    if ($cmd) { $client = $cmd.Source } else { Write-Err "mysql.exe was not found."; exit 4 }
}
$cnf = Write-MysqlClientFile $envMap
$process = $null
try {
    # Stream the SQL file to mysql.exe stdin. This avoids the mysql client's
    # interactive `source` command and safely supports backup paths with spaces.
    $dbName = Get-Setting $envMap "DB_NAME" "stock_agent"
    $quotedCnf = '"' + $cnf.Replace('\', '\\').Replace('"', '\"') + '"'
    $quotedDb = '"' + $dbName.Replace('\', '\\').Replace('"', '\"') + '"'
    $startInfo = New-Object System.Diagnostics.ProcessStartInfo
    $startInfo.FileName = $client
    $startInfo.Arguments = "--defaults-extra-file=$quotedCnf --default-character-set=utf8mb4 $quotedDb"
    $startInfo.UseShellExecute = $false
    $startInfo.RedirectStandardInput = $true
    $startInfo.RedirectStandardError = $true
    $startInfo.CreateNoWindow = $true

    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $startInfo
    if (-not $process.Start()) { throw "Could not start mysql.exe." }
    $stderrTask = $process.StandardError.ReadToEndAsync()
    $inputStream = [System.IO.File]::OpenRead($chosen.FullName)
    try {
        $inputStream.CopyTo($process.StandardInput.BaseStream)
        $process.StandardInput.BaseStream.Flush()
    } finally {
        $inputStream.Dispose()
        $process.StandardInput.Close()
    }
    $process.WaitForExit()
    $stderrText = $stderrTask.Result
    if ($process.ExitCode -ne 0) {
        if ($stderrText) { Write-Err $stderrText }
        Write-Err "Restore failed with mysql.exe exit code $($process.ExitCode)."
        exit 5
    }
} catch {
    Write-Err "Restore failed: $($_.Exception.Message)"
    exit 5
} finally {
    if ($process) { $process.Dispose() }
    Remove-Item $cnf -ErrorAction SilentlyContinue
}
$modelBackup = $chosen.FullName -replace "\.sql$", ".model.joblib"
if (Test-Path $modelBackup) {
    New-Item -ItemType Directory -Force -Path (Join-Path $Root "data\models") | Out-Null
    Copy-Item $modelBackup (Join-Path $Root "data\models\profit_probability.joblib") -Force
    Write-Info "Trained model file restored too."
}
Write-Ok "Restore finished."
exit 0
