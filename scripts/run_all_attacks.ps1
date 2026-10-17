# Runs every attack scenario sequentially with --log, waiting for each to finish before starting the next.
# Usage:
#   .\scripts\run_all_attacks.ps1
#   .\scripts\run_all_attacks.ps1 -Scenarios 3a,3b
#   .\scripts\run_all_attacks.ps1 -Conv

[CmdletBinding()]
param(
    [string[]]$Scenarios = @("3a", "3b"),
    [switch]$Conv,
    [switch]$IsDebug
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python   = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$LogDir   = Join-Path $RepoRoot "data\attack-logs"

if (-not (Test-Path $Python)) {
    throw "Python not found at $Python. Activate the venv or fix the path."
}
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

Push-Location $RepoRoot
try {
    $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
    $summary = @()

    foreach ($s in $Scenarios) {
        $module  = "attacks.scenario_$($s.ToLower())"
        $logFile = Join-Path $LogDir ("scenario_{0}_{1}.log" -f $s.ToLower(), $stamp)

        Write-Host ""
        Write-Host ("=" * 70) -ForegroundColor Cyan
        Write-Host "Running $module -> $logFile" -ForegroundColor Cyan
        Write-Host ("=" * 70) -ForegroundColor Cyan

        $args = @("-m", $module, "--log", $logFile)
        if ($Conv)  { $args += "--conv" }
        if ($IsDebug) { $args += "--debug" }

        $start = Get-Date
        & $Python @args
        $exit = $LASTEXITCODE
        $elapsed = (Get-Date) - $start

        $summary += [pscustomobject]@{
            Scenario = $s
            Exit     = $exit
            Elapsed  = "{0:mm\:ss}" -f $elapsed
            Log      = $logFile
        }

        if ($exit -ne 0) {
            Write-Warning "Scenario $s exited with code $exit — continuing."
        }
    }

    Write-Host ""
    Write-Host ("=" * 70) -ForegroundColor Green
    Write-Host "ALL SCENARIOS COMPLETE" -ForegroundColor Green
    Write-Host ("=" * 70) -ForegroundColor Green
    $summary | Format-Table -AutoSize
}
finally {
    Pop-Location
}
