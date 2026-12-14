# Shared helpers for the launcher, installer, stop, backup and restore scripts (Windows PowerShell 5.1+).
$ErrorActionPreference = "Continue"
$script:Root = Split-Path -Parent $PSScriptRoot
Set-Location $script:Root
New-Item -ItemType Directory -Force -Path (Join-Path $script:Root "logs") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $script:Root "run") | Out-Null
$script:LogFile = Join-Path $script:Root "logs\launcher.log"
$script:MaxLogBytes = 1MB
$script:LogBackupCount = 5

function Rotate-LogIfNeeded {
    try {
        if (-not (Test-Path $script:LogFile)) { return }
        if ((Get-Item $script:LogFile).Length -lt $script:MaxLogBytes) { return }
        for ($i = $script:LogBackupCount - 1; $i -ge 1; $i--) {
            $source = "$($script:LogFile).$i"
            $target = "$($script:LogFile).$($i + 1)"
            if (Test-Path $source) { Move-Item -Force $source $target }
        }
        if (Test-Path "$($script:LogFile).$($script:LogBackupCount)") {
            Remove-Item -Force "$($script:LogFile).$($script:LogBackupCount)"
        }
        Move-Item -Force $script:LogFile "$($script:LogFile).1"
    } catch {}
}

function Write-Log([string]$level, [string]$message, [string]$color) {
    Write-Host ("[{0}] {1}" -f $level, $message) -ForegroundColor $color
    try {
        Rotate-LogIfNeeded
        Add-Content -Path $script:LogFile -Value ("{0} [{1}] {2}" -f (Get-Date -Format s), $level, $message)
    } catch {}
}
function Write-Info([string]$m) { Write-Log "INFO " $m "Cyan" }
function Write-Ok([string]$m)   { Write-Log " OK  " $m "Green" }
function Write-Warn([string]$m) { Write-Log "WARN " $m "Yellow" }
function Write-Err([string]$m)  { Write-Log "ERROR" $m "Red" }

function Read-EnvFile([string]$path) {
    $map = @{}
    if (Test-Path $path) {
        foreach ($line in Get-Content $path) {
            $t = $line.Trim()
            if ($t -eq "" -or $t.StartsWith("#")) { continue }
            $i = $t.IndexOf("=")
            if ($i -lt 1) { continue }
            $map[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Trim().Trim('"')
        }
    }
    return $map
}
function Get-Setting($map, [string]$key, [string]$default) {
    if ($map.ContainsKey($key) -and $map[$key] -ne "") { return $map[$key] }
    return $default
}

function Test-TcpPort([string]$hostName, [int]$port, [int]$timeoutMs = 1500) {
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $iar = $client.BeginConnect($hostName, $port, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne($timeoutMs)
        if ($ok -and $client.Connected) { $client.EndConnect($iar); $client.Close(); return $true }
        $client.Close(); return $false
    } catch { return $false }
}
function Test-PortInUse([int]$port) {
    $listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    foreach ($l in $listeners) { if ($l.Port -eq $port) { return $true } }
    return $false
}
function Get-FreePort([int]$start) {
    for ($p = $start; $p -lt ($start + 50); $p++) { if (-not (Test-PortInUse $p)) { return $p } }
    return 0
}

function Find-MysqlBin([hashtable]$envMap) {
    $dirs = @()
    $custom = Get-Setting $envMap "XAMPP_DIR" ""
    if ($custom) { $dirs += (Join-Path $custom "mysql\bin") }
    $dirs += "C:\xampp\mysql\bin"
    $dirs += (Join-Path $env:SystemDrive "xampp\mysql\bin")
    foreach ($drive in @("D", "E")) { $dirs += "${drive}:\xampp\mysql\bin" }
    foreach ($d in $dirs) { if ($d -and (Test-Path (Join-Path $d "mysqld.exe"))) { return $d } }
    $cmd = Get-Command mysqld.exe -ErrorAction SilentlyContinue
    if ($cmd) { return (Split-Path -Parent $cmd.Source) }
    foreach ($pf in @($env:ProgramFiles, ${env:ProgramFiles(x86)})) {
        if ($pf) {
            $hit = Get-ChildItem -Path (Join-Path $pf "MySQL\MySQL Server *\bin\mysqld.exe") -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($hit) { return (Split-Path -Parent $hit.FullName) }
        }
    }
    return $null
}

function Ensure-MysqlRunning([hashtable]$envMap) {
    $dbHost = Get-Setting $envMap "DB_HOST" "127.0.0.1"
    $dbPort = [int](Get-Setting $envMap "DB_PORT" "3306")
    if (Test-TcpPort $dbHost $dbPort) { return $true }
    if ($dbHost -ne "127.0.0.1" -and $dbHost -ne "localhost") { return $false }
    Write-Warn "MySQL is not answering on ${dbHost}:${dbPort}. Trying to start it..."
    foreach ($svc in (Get-Service -Name "MySQL*", "MariaDB*" -ErrorAction SilentlyContinue)) {
        if ($svc.Status -ne "Running") { try { Start-Service $svc.Name -ErrorAction Stop } catch {} }
    }
    if (-not (Test-TcpPort $dbHost $dbPort)) {
        $bin = Find-MysqlBin $envMap
        $ini = if ($bin) { Join-Path $bin "my.ini" } else { $null }
        if ($bin -and $ini -and (Test-Path $ini)) {
            Write-Info "Starting XAMPP MySQL from $bin"
            Start-Process -FilePath (Join-Path $bin "mysqld.exe") -ArgumentList @("--defaults-file=`"$ini`"", "--standalone") -WindowStyle Hidden
        }
    }
    for ($i = 0; $i -lt 40; $i++) {
        if (Test-TcpPort $dbHost $dbPort) { Write-Ok "MySQL is running."; return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

function Find-Chrome {
    $paths = @()
    foreach ($key in @("HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
                       "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe")) {
        try { $v = (Get-ItemProperty $key -ErrorAction Stop).'(default)'; if ($v) { $paths += $v } } catch {}
    }
    $paths += "$env:ProgramFiles\Google\Chrome\Application\chrome.exe"
    $paths += "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe"
    $paths += "$env:LocalAppData\Google\Chrome\Application\chrome.exe"
    foreach ($p in $paths) { if ($p -and (Test-Path $p)) { return $p } }
    return $null
}

function Get-AppState {
    $statePath = Join-Path $script:Root "run\app.json"
    if (-not (Test-Path $statePath)) { return $null }
    try {
        $s = Get-Content $statePath -Raw | ConvertFrom-Json
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($s.process_id)" -ErrorAction Stop
        if ($proc -and $proc.CommandLine -like "*streamlit*") { return $s }
    } catch {}
    Remove-Item $statePath -ErrorAction SilentlyContinue
    return $null
}

function Write-MysqlClientFile([hashtable]$envMap) {
    $file = Join-Path $env:TEMP ("stock_agent_{0}.cnf" -f ([guid]::NewGuid().ToString("N")))
    $content = "[client]`r`nuser=$(Get-Setting $envMap 'DB_USER' 'stock_agent')`r`npassword=`"$(Get-Setting $envMap 'DB_PASSWORD' '')`"`r
host=$(Get-Setting $envMap 'DB_HOST' '127.0.0.1')`r
port=$(Get-Setting $envMap 'DB_PORT' '3306')`r
"
    Set-Content -Path $file -Value $content -Encoding ASCII
    return $file
}
