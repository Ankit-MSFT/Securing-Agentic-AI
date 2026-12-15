# No Pester dependency: all launches and process/network queries are mocked.
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "launch_hardened.ps1")
$checks = 0

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { throw "FAILED: $Message" }
    $script:checks++
}

function Assert-Throws {
    param([scriptblock]$Action, [string]$Message)
    try { & $Action | Out-Null }
    catch {
        if ($_.Exception.Message -notlike "*$Message*") { throw }
        $script:checks++
        return
    }
    throw "FAILED: expected error containing '$Message'"
}

function New-TestState {
    param([string]$ServerStep = "", [int]$UiPort = 0, [string]$AttackModule = "")
    $processes = @()
    $listeners = @()
    if ($ServerStep) {
        $processes += [pscustomobject]@{
            ProcessId = 901; Name = "python.exe"
            CommandLine = "python.exe -m agents.hardened.steps.$ServerStep.server"
        }
        $listeners += [pscustomobject]@{ LocalPort = 8000; OwningProcess = 901 }
    }
    if ($UiPort) { $listeners += [pscustomobject]@{ LocalPort = $UiPort; OwningProcess = 902 } }
    if ($AttackModule) {
        $processes += [pscustomobject]@{
            ProcessId = 903; Name = "python.exe"; CommandLine = "python.exe -m $AttackModule --runs 2"
        }
    }
    [pscustomobject]@{ Processes = $processes; Listeners = $listeners }
}

$versions = @(Get-HardenedVersions)
foreach ($number in @(1, 2, 3, 4, 5, 6, 93)) {
    Assert-True ((Resolve-HardenedVersion -Versions $versions -Selection "$number").CanLaunch) "Step $number discovered"
}
Assert-True ((Resolve-HardenedVersion -Versions $versions -Selection "04").Number -eq 4) "Leading-zero selection"
Assert-True ((Resolve-HardenedVersion -Versions $versions -Selection "step_05_human_review").Number -eq 5) "Folder-name selection"
Assert-Throws { Resolve-HardenedVersion -Versions $versions -Selection "92" } "no app/server pair"
Assert-Throws { Resolve-HardenedVersion -Versions $versions -Selection "999" } "Unknown version"
Assert-True (-not (Assert-LauncherSafe -State (New-TestState) -SelectedStep "step_04_memory_integrity")) "Free ports"
Assert-True (Assert-LauncherSafe -State (New-TestState -ServerStep "step_04_memory_integrity") -SelectedStep "step_04_memory_integrity") "Matching server reused"
Assert-Throws {
    Assert-LauncherSafe -State (New-TestState -ServerStep "step_03_intent_guardrails") -SelectedStep "step_04_memory_integrity"
} "another/unknown server"
Assert-Throws {
    Assert-LauncherSafe -State (New-TestState -UiPort 8501) -SelectedStep "step_04_memory_integrity"
} "8501"
foreach ($module in @("attacks.baseline.scenario_1b", "attacks.hardened.steps.step_04_memory_integrity.scenario_1b")) {
    Assert-Throws {
        Assert-LauncherSafe -State (New-TestState -AttackModule $module) -SelectedStep "step_04_memory_integrity"
    } "ASR runner is active"
}
$unknown = New-TestState
$unknown.Listeners = @([pscustomobject]@{ LocalPort = 8000; OwningProcess = 999 })
Assert-Throws { Assert-LauncherSafe -State $unknown -SelectedStep "step_04_memory_integrity" } "another/unknown server"

$script:httpStatus = 401
$script:httpFailure = ""
function Invoke-WebRequest {
    param($Uri, $Method, $ContentType, $Body, [switch]$UseBasicParsing, $TimeoutSec, $ErrorAction)
    switch ($script:httpFailure) {
        "web" { throw [System.Net.WebException]::new("synthetic connection failure") }
        "http" { throw [System.Net.Http.HttpRequestException]::new("synthetic connection failure") }
        "unexpected" { throw [System.InvalidOperationException]::new("unexpected probe failure") }
    }
    return [pscustomobject]@{ StatusCode = $script:httpStatus }
}
Assert-True (Test-HardenedMcpReady) "Protected HTTP endpoint is ready"
$script:httpStatus = 200
Assert-True (-not (Test-HardenedMcpReady)) "Unauthenticated success is not a hardened endpoint"
$script:httpFailure = "web"
Assert-True (-not (Test-HardenedMcpReady)) "Windows PowerShell connection failure remains not-ready"
$script:httpFailure = "http"
Assert-True (-not (Test-HardenedMcpReady)) "PowerShell Core connection failure remains not-ready"
$script:httpFailure = "unexpected"
Assert-Throws { Test-HardenedMcpReady } "unexpected probe failure"

$script:state = New-TestState
$script:serversStarted = 0
$script:uisStarted = @()
$script:probes = 0
function Get-LauncherRuntimeState { return $script:state }
function Start-HardenedMcpWindow {
    param([string]$SelectedStep)
    $script:serversStarted++
    $script:state = New-TestState -ServerStep $SelectedStep
}
function Start-HardenedUi {
    param([string]$SelectedStep)
    $script:uisStarted += $SelectedStep
}
function Test-HardenedMcpReady {
    $script:probes++
    return $true
}

Assert-True (@(Invoke-HardenedLauncher -List).Count -eq $versions.Count) "List is side-effect-free"
Invoke-HardenedLauncher -Step "4" -WhatIf
Assert-True ($script:serversStarted -eq 0 -and $script:uisStarted.Count -eq 0 -and $script:probes -eq 0) "WhatIf launches/probes nothing"
Invoke-HardenedLauncher -Step "4"
Assert-True ($script:serversStarted -eq 1 -and $script:uisStarted[0] -eq "step_04_memory_integrity") "Starts matching server and selected UI"
Invoke-HardenedLauncher -Step "4"
Assert-True ($script:serversStarted -eq 1 -and $script:uisStarted.Count -eq 2) "Reuses existing matching server"
$script:state = New-TestState -AttackModule "attacks.hardened.steps.step_04_memory_integrity.scenario_1b"
Assert-Throws { Invoke-HardenedLauncher -Step "5" } "ASR runner is active"
Assert-True ($script:serversStarted -eq 1 -and $script:uisStarted.Count -eq 2) "Active ASR prevents all launches"
$script:state = New-TestState
Assert-Throws { Wait-HardenedMcp -SelectedStep "step_04_memory_integrity" -TimeoutSeconds 0 } "did not become ready"

$script:answers = [System.Collections.Generic.Queue[string]]::new()
$script:answers.Enqueue("not-a-step")
$script:answers.Enqueue("92")
$script:answers.Enqueue("5")
function Read-Host { param([string]$Prompt) return $script:answers.Dequeue() }
Invoke-HardenedLauncher -WarningAction SilentlyContinue
Assert-True ($script:uisStarted[-1] -eq "step_05_human_review") "Menu retries invalid/non-UI choices then launches selected version"
$script:answers.Enqueue("q")
$previousLaunches = $script:uisStarted.Count
Invoke-HardenedLauncher
Assert-True ($script:uisStarted.Count -eq $previousLaunches) "Quit launches nothing"

Write-Host "$checks launcher checks passed. No real server, UI, browser, database write or network request was started." -ForegroundColor Green
