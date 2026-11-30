<#
.SYNOPSIS
    BJUT campus network probe and auto-reconnect runner for Windows.
.DESCRIPTION
    - Invoked every 10 minutes by Windows Task Scheduler (-Quiet) or manually in terminal.
    - Clears all HTTP/HTTPS/SOCKS proxy environment variables for direct intranet portal access.
    - Prevents overlapping runs via a PID-checked lock file (.run.lock).
#>
param(
    [Alias("q")]
    [switch]$Quiet,

    [Alias("f")]
    [switch]$Force,

    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)

$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

# Support GNU-style --quiet / --force flags passed via ExtraArgs (e.g. from autologin.cmd)
$ForwardedArgs = @()
if ($ExtraArgs) {
    foreach ($a in $ExtraArgs) {
        if ($a -eq "--quiet" -or $a -eq "-q") {
            $Quiet = $true
        } elseif ($a -eq "--force" -or $a -eq "-f") {
            $Force = $true
        } else {
            $ForwardedArgs += $a
        }
    }
}

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$LogFile = Join-Path $Root "autologin.log"
$LockFile = Join-Path $Root ".run.lock"

function Get-Timestamp {
    return (Get-Date -Format "yyyy-MM-dd HH:mm:ss")
}

function Write-RunLog([string]$Message) {
    if (-not $Quiet) {
        Write-Host $Message
    }
    Add-Content -Path $LogFile -Value $Message -Encoding UTF8 -ErrorAction SilentlyContinue
}

# Resolve Python interpreter (.venv -> venv -> python -> py -3)
$PyExe = $null
$PyPrefixArgs = @()
$VenvCandidates = @(
    (Join-Path $Root ".venv\Scripts\python.exe"),
    (Join-Path $Root "venv\Scripts\python.exe")
)
foreach ($cand in $VenvCandidates) {
    if (Test-Path $cand) {
        $PyExe = $cand
        break
    }
}
if (-not $PyExe) {
    $cmdPy = Get-Command python -ErrorAction SilentlyContinue
    if ($cmdPy) {
        $PyExe = $cmdPy.Source
    } else {
        $cmdPyLauncher = Get-Command py -ErrorAction SilentlyContinue
        if ($cmdPyLauncher) {
            $PyExe = $cmdPyLauncher.Source
            $PyPrefixArgs = @("-3")
        }
    }
}

if (-not $PyExe) {
    Write-RunLog "[$(Get-Timestamp)] [ERROR] Python 3 interpreter not found."
    if ($Quiet) { exit 0 } else { exit 1 }
}

# Prevent overlapping executions; clean up stale lock if previous PID no longer exists
if (Test-Path $LockFile) {
    $stale = $true
    try {
        $oldPidText = (Get-Content -Path $LockFile -Raw -ErrorAction Stop).Trim()
        if ($oldPidText -match '^\d+$') {
            $proc = Get-Process -Id ([int]$oldPidText) -ErrorAction SilentlyContinue
            if ($proc) { $stale = $false }
        }
    } catch {
        $stale = $true
    }

    if (-not $stale) {
        Write-RunLog "[$(Get-Timestamp)] Previous probe (PID $oldPidText) is still running; skipping."
        exit 0
    }
    Remove-Item -Path $LockFile -Recurse -Force -ErrorAction SilentlyContinue
}

try {
    Set-Content -Path $LockFile -Value $PID -Encoding ASCII -Force -ErrorAction SilentlyContinue

    # Bypass all proxies for campus intranet portal
    $proxyVars = @(
        "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
        "http_proxy", "https_proxy", "all_proxy",
        "SAND_HTTP_PROXY", "SAND_HTTPS_PROXY", "SAND_ALL_PROXY"
    )
    foreach ($v in $proxyVars) {
        Remove-Item "Env:$v" -ErrorAction SilentlyContinue
    }
    $env:NO_PROXY = "*"
    $env:no_proxy = "*"
    $env:PYTHONWARNINGS = "ignore"
    $env:PYTHONUTF8 = "1"
    $env:PYTHONIOENCODING = "utf-8"

    $ScriptPath = Join-Path $Root "bjut_auto_login_with_config.py"
    $PyArgs = @() + $PyPrefixArgs + @("-u", $ScriptPath)
    if ($Force) { $PyArgs += "--force" }
    if ($Quiet) { $PyArgs += "--non-interactive" }
    if ($ForwardedArgs.Count -gt 0) { $PyArgs += $ForwardedArgs }

    Write-RunLog "===== [$(Get-Timestamp)] BJUT network probe started ====="

    if ($Quiet) {
        $output = & $PyExe @PyArgs 2>&1
        $rc = $LASTEXITCODE
        if ($output) {
            $output | ForEach-Object { "$_" } | Out-File -FilePath $LogFile -Append -Encoding UTF8
        }
    } else {
        # Avoid Tee-Object -FilePath in Windows PowerShell 5.1 (writes UTF-16LE, corrupting UTF-8 logs)
        & $PyExe @PyArgs 2>&1 | ForEach-Object {
            $line = "$_"
            Write-Host $line
            Add-Content -Path $LogFile -Value $line -Encoding UTF8 -ErrorAction SilentlyContinue
        }
        $rc = $LASTEXITCODE
    }

    Write-RunLog "===== [$(Get-Timestamp)] BJUT network probe finished (exit=$rc) ====="

    if (-not $Quiet) {
        if ($rc -eq 0) {
            Write-Host "[OK] Probe finished. Log: $LogFile"
        } else {
            Write-Host "[WARN] Probe exited with code $rc. Log: $LogFile"
        }
        exit $rc
    }
    exit 0
} finally {
    Remove-Item -Path $LockFile -Recurse -Force -ErrorAction SilentlyContinue
}
