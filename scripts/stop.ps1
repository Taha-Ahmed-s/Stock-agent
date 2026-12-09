# Stops the local web server started by Start App.bat. MySQL is left running (it is shared with XAMPP).
. "$PSScriptRoot\common.ps1"
$state = Get-AppState
if (-not $state) {
    Write-Info "The application is not running."
    exit 0
}
Write-Info "Stopping the application (process $($state.process_id), port $($state.port)) ..."
& taskkill /PID $state.process_id /T /F | Out-Null
# also stop anything still listening on that port that is our Streamlit server
try {
    foreach ($c in (Get-NetTCPConnection -LocalPort $state.port -State Listen -ErrorAction SilentlyContinue)) {
        $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($c.OwningProcess)" -ErrorAction SilentlyContinue
        if ($p -and $p.CommandLine -like "*streamlit*") { & taskkill /PID $c.OwningProcess /T /F | Out-Null }
    }
} catch {}
Start-Sleep -Seconds 1
Remove-Item (Join-Path $Root "run\app.json") -ErrorAction SilentlyContinue
if (Test-PortInUse ([int]$state.port)) { Write-Err "The port is still in use. Close the app window or restart Windows."; exit 1 }
Write-Ok "Application stopped. (Database writes are transactional, so stopping never leaves half-saved data.)"
exit 0
