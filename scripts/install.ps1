# One-time setup: Python virtual environment, packages, MySQL database + user, .env, schema.
. "$PSScriptRoot\common.ps1"
$envPath = Join-Path $Root ".env"
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"

function Find-Python {
    $candidates = @(@("py", "-3.12"), @("py", "-3.11"), @("py", "-3.10"), @("py", "-3"), @("python"))
    foreach ($c in $candidates) {
        try {
            $exe = $c[0]; $extra = @()
            if ($c.Count -gt 1) { $extra = $c[1..($c.Count - 1)] }
            $out = & $exe @extra -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) {
                if ([version]$out -ge [version]"3.10") { return @{ Exe = $exe; Args = $extra; Version = $out } }
            }
        } catch {}
    }
    return $null
}

Write-Info "Step 1/5: Python"
if (-not (Test-Path $venvPy)) {
    $py = Find-Python
    if (-not $py) {
        Write-Err "Python 3.10 or newer was not found."
        Write-Err "Install it from https://www.python.org/downloads/ and tick 'Add python.exe to PATH', then run Install.bat again."
        exit 1
    }
    Write-Info "Using Python $($py.Version). Creating the virtual environment (.venv) ..."
    & $py.Exe @($py.Args) -m venv (Join-Path $Root ".venv")
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPy)) { Write-Err "Could not create the virtual environment."; exit 1 }
}
Write-Ok "Python environment ready."

Write-Info "Step 2/5: Installing packages (needs internet, can take a few minutes) ..."
& $venvPy -m pip install --upgrade pip
& $venvPy -m pip install -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) { Write-Err "Package installation failed. Check your internet connection and run Install.bat again."; exit 1 }
Write-Ok "Packages installed."

Write-Info "Step 3/5: MySQL"
$envMap = Read-EnvFile $envPath
$bin = Find-MysqlBin $envMap
if ($bin) {
    Write-Info "Found MySQL/XAMPP at $bin"
    $ini = Join-Path $bin "my.ini"
    if ((Test-Path $ini) -and -not $envMap.ContainsKey("DB_PORT")) {
        $m = Select-String -Path $ini -Pattern '^\s*port\s*=\s*(\d+)' | Select-Object -First 1
        if ($m) { $env:INSTALL_DB_PORT = $m.Matches[0].Groups[1].Value; Write-Info "MySQL port from my.ini: $($env:INSTALL_DB_PORT)" }
    }
} else {
    Write-Warn "XAMPP/MySQL was not found in the usual places. If MySQL is installed elsewhere it must already be running."
}
$probePort = if ($env:INSTALL_DB_PORT) { $env:INSTALL_DB_PORT } else { Get-Setting $envMap "DB_PORT" "3306" }
$probeMap = @{ DB_HOST = "127.0.0.1"; DB_PORT = $probePort }
if ($bin) { $probeMap["XAMPP_DIR"] = (Split-Path -Parent (Split-Path -Parent $bin)) }
if (-not (Ensure-MysqlRunning $probeMap)) {
    Write-Err "MySQL is not running. Open the XAMPP Control Panel, click Start next to MySQL, then run Install.bat again."
    Write-Err "If MySQL is not installed: install XAMPP (https://www.apachefriends.org) or MySQL 8 (https://dev.mysql.com/downloads/installer/)."
    exit 2
}

if (-not (Test-Path $envPath)) {
    $email = Read-Host "Your email address for SEC data requests (SEC asks for a contact; press Enter to skip)"
    if ($email -match "^[^@\s]+@[^@\s]+\.[^@\s]+$") { $env:INSTALL_SEC_USER_AGENT = "StockOpportunityResearchAgent $email" }
}

Write-Info "Step 4/5: Creating the database and a dedicated database user"
$env:DB_ADMIN_USER = "root"
$env:DB_ADMIN_PASSWORD = ""
& $venvPy -m agent.db_setup init
$code = $LASTEXITCODE
if ($code -eq 11) {
    Write-Warn "MySQL root needs a password (XAMPP's default is empty)."
    $secure = Read-Host "Enter the MySQL root password (typing is hidden; it is not saved anywhere)" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    $env:DB_ADMIN_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    & $venvPy -m agent.db_setup init
    $code = $LASTEXITCODE
}
Remove-Item Env:DB_ADMIN_PASSWORD -ErrorAction SilentlyContinue
if ($code -ne 0) { Write-Err "Database setup failed (see message above)."; exit 3 }

Write-Info "Step 5/5: Creating tables"
& $venvPy -m agent.db_setup migrate
if ($LASTEXITCODE -ne 0) { Write-Err "Creating tables failed."; exit 3 }

try {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut((Join-Path $desktop "Stock Opportunity Agent.lnk"))
    $lnk.TargetPath = (Join-Path $Root "Start App.bat")
    $lnk.WorkingDirectory = $Root
    $lnk.Save()
    Write-Ok "Desktop shortcut created."
} catch { Write-Warn "Could not create a desktop shortcut (not important)." }

Write-Ok "Installation finished. Double-click 'Start App.bat' (or the desktop shortcut) to run the app."
exit 0
