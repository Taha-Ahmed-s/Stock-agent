# Starts MySQL (if needed), applies migrations, starts the local web server and opens Chrome.
. "$PSScriptRoot\common.ps1"
$title = "Stock Opportunity Agent"
$envPath = Join-Path $Root ".env"
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"

if (-not (Test-Path $envPath) -or -not (Test-Path $venvPy)) {
    Write-Err "The app is not installed yet. Double-click Install.bat first."
    exit 1
}
$envMap = Read-EnvFile $envPath
$wantPort = [int](Get-Setting $envMap "APP_PORT" "8501")
$appMode = (Get-Setting $envMap "CHROME_APP_MODE" "true").ToLower() -eq "true"

function Open-App([string]$url) {
    $open = Get-Process chrome -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -like "*$title*" }
    if ($open) { Write-Ok "$title is already open in Chrome (not opening another window)."; return }
    $chrome = Find-Chrome
    if ($chrome) {
        if ($appMode) { Start-Process -FilePath $chrome -ArgumentList "--app=$url" } else { Start-Process -FilePath $chrome -ArgumentList $url }
        Write-Ok "Opened Chrome at $url"
    } else {
        Write-Warn "Google Chrome was not found. Opening your default browser instead."
        Start-Process $url
    }
}

# 1. Already running? Do not start a second copy.
$state = Get-AppState
if ($state) {
    Write-Ok "The app is already running on port $($state.port)."
    Open-App "http://localhost:$($state.port)"
    exit 0
}

# 2. MySQL
if (-not (Ensure-MysqlRunning $envMap)) {
    $p = Get-Setting $envMap "DB_PORT" "3306"
    Write-Err "MySQL is not running on port $p and could not be started automatically."
    Write-Err "Open the XAMPP Control Panel, click Start next to MySQL, then run Start App.bat again."
    exit 2
}

# 3. Schema
Write-Info "Checking the database..."
& $venvPy -m agent.db_setup migrate
if ($LASTEXITCODE -ne 0) {
    Write-Err "The database check failed (see the message above and logs\app.log)."
    exit 3
}

# 4. Port
$port = $wantPort
if (Test-PortInUse $port) {
    $port = Get-FreePort ($wantPort + 1)
    if ($port -eq 0) { Write-Err "No free port found near $wantPort. Change APP_PORT in .env."; exit 4 }
    Write-Warn "Port $wantPort is used by another program. Using port $port instead."
}

# 5. Start the web server (hidden window, logs to logs\server.*.log)
Write-Info "Starting the application on port $port ..."
$argList = "-m streamlit run app.py --server.port $port --server.address 127.0.0.1 --server.headless true --browser.gatherUsageStats false"
$proc = Start-Process -FilePath $venvPy -ArgumentList $argList -WorkingDirectory $Root -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $Root "logs\server.out.log") -RedirectStandardError (Join-Path $Root "logs\server.err.log")
@{ process_id = $proc.Id; port = $port; started = (Get-Date).ToString("s") } | ConvertTo-Json | Set-Content (Join-Path $Root "run\app.json")

# 6. Wait until it answers
$healthy = $false
for ($i = 0; $i -lt 60; $i++) {
    if ($proc.HasExited) { break }
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$port/_stcore/health" -TimeoutSec 2
        if ($r.StatusCode -eq 200) { $healthy = $true; break }
    } catch {}
    Start-Sleep -Seconds 1
}
if (-not $healthy) {
    Write-Err "The application did not start. Last lines of logs\server.err.log:"
    if (Test-Path (Join-Path $Root "logs\server.err.log")) { Get-Content (Join-Path $Root "logs\server.err.log") -Tail 15 }
    Remove-Item (Join-Path $Root "run\app.json") -ErrorAction SilentlyContinue
    if (-not $proc.HasExited) { & taskkill /PID $proc.Id /T /F | Out-Null }
    exit 5
}
Write-Ok "Application is running."
Open-App "http://localhost:$port"
exit 0
