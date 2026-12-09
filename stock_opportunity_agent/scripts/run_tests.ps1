# Runs the automated tests and the live database self-test.
. "$PSScriptRoot\common.ps1"
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) { Write-Err "Run Install.bat first."; exit 1 }
$envMap = Read-EnvFile (Join-Path $Root ".env")
if (-not (Ensure-MysqlRunning $envMap)) { Write-Err "MySQL is not running."; exit 2 }
Write-Info "Unit tests"
& $venvPy -m pytest -q
$a = $LASTEXITCODE
Write-Info "Database create / read / update / delete self-test"
& $venvPy -m agent.db_setup selftest
$b = $LASTEXITCODE
if ($a -eq 0 -and $b -eq 0) { Write-Ok "Everything passed."; exit 0 }
Write-Err "Some checks failed. See the output above."; exit 1
