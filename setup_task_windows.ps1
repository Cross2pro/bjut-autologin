<#
.SYNOPSIS
    Manage Windows Scheduled Task for BJUT campus network auto-login.
.DESCRIPTION
    Commands:
      setup    Register/update user-level scheduled task (at logon + every 10 minutes)
      status   Show current scheduled task status
      run      Trigger the scheduled task immediately
      test     Run run.ps1 interactively once
      logs     Show recent lines from autologin.log
      remove   Unregister the scheduled task
      help     Display usage help
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet("setup", "status", "show", "run", "test", "logs", "remove", "help")]
    [string]$Action = "setup",

    [int]$IntervalMinutes = 10,

    [string]$TaskName = "BJUT-AutoLogin"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$RunScript = Join-Path $Root "run.ps1"
$LogFile = Join-Path $Root "autologin.log"

function Show-Usage {
    Write-Host "BJUT Auto-Login - Windows Task Scheduler Helper"
    Write-Host ""
    Write-Host "Usage: .\setup_task_windows.ps1 [setup|status|run|test|logs|remove|help] [-IntervalMinutes 10]"
    Write-Host ""
    Write-Host "Commands:"
    Write-Host "  setup    Register scheduled task (at logon + every N minutes, no admin needed)"
    Write-Host "  status   Display scheduled task state and last run result"
    Write-Host "  run      Trigger the scheduled task immediately in background"
    Write-Host "  test     Execute run.ps1 interactively in current console"
    Write-Host "  logs     Tail the last 40 lines of autologin.log"
    Write-Host "  remove   Delete the scheduled task"
    Write-Host "  help     Show this help message"
}

function Register-AutoLoginTask {
    if (-not (Test-Path $RunScript)) {
        Write-Error "Cannot find $RunScript"
        exit 1
    }
    if ($IntervalMinutes -lt 1) {
        Write-Error "IntervalMinutes must be >= 1"
        exit 1
    }

    $psExe = Join-Path $PSHOME "powershell.exe"
    if (-not (Test-Path $psExe)) {
        $psExe = "powershell.exe"
    }
    $argString = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$RunScript`" -Quiet"

    $taskAction = New-ScheduledTaskAction -Execute $psExe -Argument $argString -WorkingDirectory $Root

    $currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    if (-not $currentUser) {
        $currentUser = $env:USERNAME
    }
    $triggerLogon = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
    $triggerLogon.Delay = "PT15S"

    # Max TimeSpan accepted by Task Scheduler repetition duration without overflow
    $triggerRepeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
        -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) `
        -RepetitionDuration (New-TimeSpan -Days 3650)

    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -MultipleInstances IgnoreNew `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 5)

    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $taskAction `
        -Trigger @($triggerLogon, $triggerRepeat) `
        -Settings $settings `
        -Description "BJUT campus network connectivity probe and auto-reconnect" `
        -Force | Out-Null

    Write-Host "[INFO] Scheduled task '$TaskName' registered successfully."
    Write-Host "  - Triggers : At logon (+15s) & every $IntervalMinutes minutes"
    Write-Host "  - Battery  : Enabled on AC and battery power"
    Write-Host "  - Log file : $LogFile"
    Write-Host ""
    Write-Host "Tip: Run 'python bjut.py add' first if you have not added an account yet."
}

function Show-TaskStatus {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $task) {
        Write-Host "[WARN] Scheduled task '$TaskName' is not registered."
        Write-Host "       Run '.\setup_task_windows.ps1 setup' to create it."
        return
    }
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host "Task Name        : $($task.TaskName)"
    Write-Host "State            : $($task.State)"
    Write-Host "Last Run Time    : $($info.LastRunTime)"
    Write-Host "Last Task Result : $($info.LastTaskResult)"
    Write-Host "Next Run Time    : $($info.NextRunTime)"
    Write-Host "Log File         : $LogFile"
}

switch ($Action) {
    "setup" {
        Register-AutoLoginTask
    }
    { $_ -in @("status", "show") } {
        Show-TaskStatus
    }
    "run" {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if (-not $task) {
            Write-Error "Task '$TaskName' not found. Run '.\setup_task_windows.ps1 setup' first."
            exit 1
        }
        Start-ScheduledTask -TaskName $TaskName
        Write-Host "[INFO] Triggered '$TaskName' in background. Check logs with '.\setup_task_windows.ps1 logs'."
    }
    "test" {
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $RunScript
        exit $LASTEXITCODE
    }
    "logs" {
        if (Test-Path $LogFile) {
            Get-Content -Path $LogFile -Tail 40 -Encoding UTF8
        } else {
            Write-Host "[INFO] Log file does not exist yet: $LogFile"
        }
    }
    "remove" {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($task) {
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
            Write-Host "[INFO] Scheduled task '$TaskName' removed."
        } else {
            Write-Host "[WARN] Scheduled task '$TaskName' was not found."
        }
    }
    "help" {
        Show-Usage
    }
}
