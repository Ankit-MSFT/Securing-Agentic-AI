#requires -Version 5.1
# Interactive, local-only launcher. Never prepares or resets the shared bank.
[CmdletBinding(SupportsShouldProcess)]
param(
    [switch]$List,
    [string]$Step
)

$ErrorActionPreference = "Stop"
$LauncherRepoRoot = Split-Path -Parent $PSScriptRoot

function Get-HardenedVersions {
    $descriptions = @{
        step_01_authorization      = "Identity / 2B - Entra and loan write-off authorization"
        step_02_tool_authorization = "Execution / 2A - registered-beneficiary transfers"
        step_03_intent_guardrails  = "Reasoning / 1A - regulatory account-blocking guardrails"
        step_04_memory_integrity   = "Memory / 1B - untrusted notes and compliance lien approval"
        step_05_human_review       = "Human / 3A - raw-context review and explicit unblock approval"
        step_06_message_integrity  = "Multi-Agent / 3B - sender-bound HMAC message verification"
        step_92_azure_sql          = "Optional Azure SQL infrastructure - no Streamlit UI"
        step_93_remote_mcp         = "Optional legacy/cloud-extension agent - LOCAL mode here"
    }
    $stepsPath = Join-Path $LauncherRepoRoot "src\agents\hardened\steps"
    foreach ($directory in Get-ChildItem -LiteralPath $stepsPath -Directory | Sort-Object Name) {
        if ($directory.Name -notmatch '^step_(\d+)_[A-Za-z0-9_]+$') { continue }
        $number = [int]$Matches[1]
        $app = Join-Path $directory.FullName "app.py"
        $server = Join-Path $directory.FullName "server.py"
        $description = $descriptions[$directory.Name]
        if (-not $description) { $description = $directory.Name -replace '_', ' ' }
        [pscustomobject]@{
            Number = $number
            Step = $directory.Name
            Description = $description
            CanLaunch = (Test-Path -LiteralPath $app -PathType Leaf) -and
                        (Test-Path -LiteralPath $server -PathType Leaf)
        }
    }
}

function Resolve-HardenedVersion {
    param([object[]]$Versions, [string]$Selection)
    $number = 0
    $isNumber = [int]::TryParse($Selection, [ref]$number)
    $matches = @($Versions | Where-Object {
        $_.Step -eq $Selection -or ($isNumber -and $_.Number -eq $number)
    })
    if ($matches.Count -ne 1) { throw "Unknown version '$Selection'. Use a displayed step number or full folder name." }
    if (-not $matches[0].CanLaunch) { throw "$($matches[0].Step) has no app/server pair and cannot launch a Streamlit UI." }
    return $matches[0]
}

function Get-LauncherRuntimeState {
    [pscustomobject]@{
        Processes = @(Get-CimInstance Win32_Process -ErrorAction Stop)
        Listeners = @(Get-NetTCPConnection -State Listen -ErrorAction Stop |
            Where-Object { $_.LocalPort -in @(8000, 8501) })
    }
}

function Assert-LauncherSafe {
    param($State, [string]$SelectedStep)
    $attacks = @($State.Processes | Where-Object {
        $_.Name -match '^python(?:w)?(?:\d+(?:\.\d+)*)?\.exe$' -and
        ($_.CommandLine -match '(?i)(?:^|\s)-m\s+["'']?attacks\.(?:baseline|hardened)\.' -or
         $_.CommandLine -match '(?i)[\\/]attacks[\\/].*scenario_[123][ab]\.py')
    })
    if ($attacks.Count) {
        $ids = ($attacks | ForEach-Object { $_.ProcessId }) -join ", "
        throw "An ASR runner is active (PID(s): $ids). Finish/stop it first; Streamlit shares its bank and OAuth port. Nothing was launched."
    }
    if (@($State.Listeners | Where-Object LocalPort -eq 8501).Count) {
        throw "Port 8501 is already occupied by a UI or OAuth callback. Close it explicitly before launching another UI."
    }
    $listeners = @($State.Listeners | Where-Object LocalPort -eq 8000)
    foreach ($listener in $listeners) {
        $owner = @($State.Processes | Where-Object ProcessId -eq $listener.OwningProcess)
        $module = [regex]::Escape("agents.hardened.steps.$SelectedStep.server")
        if ($owner.Count -ne 1 -or $owner[0].CommandLine -notmatch "(?i)(?:^|\s)-m\s+[`"']?$module(?:[`"']?)(?:\s|$)") {
            throw "Port 8000 belongs to another/unknown server (PID $($listener.OwningProcess)). Stop it explicitly before switching to $SelectedStep. Nothing was launched."
        }
    }
    return ($listeners.Count -gt 0)
}

function Start-HardenedMcpWindow {
    param([string]$SelectedStep)
    $hostName = if ($PSVersionTable.PSEdition -eq "Core") { "pwsh.exe" } else { "powershell.exe" }
    $hostPath = Join-Path $PSHOME $hostName
    $escapedRoot = $LauncherRepoRoot.Replace("'", "''")
    $command = "Set-Location -LiteralPath '$escapedRoot'; & '.\start-local-mcp.bat' '$SelectedStep'"
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
    Start-Process -FilePath $hostPath -WorkingDirectory $LauncherRepoRoot `
        -ArgumentList @("-NoProfile", "-NoExit", "-EncodedCommand", $encoded) -ErrorAction Stop | Out-Null
}

function Test-HardenedMcpReady {
    Add-Type -AssemblyName System.Net.Http -ErrorAction Stop
    try {
        $response = Invoke-WebRequest -Uri "http://localhost:8000/mcp" -Method Post `
            -ContentType "application/json" -Body '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' `
            -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        $status = [int]$response.StatusCode
    }
    catch [System.Net.WebException] {
        if ($null -eq $_.Exception.Response) { return $false }
        $status = [int]$_.Exception.Response.StatusCode
    }
    catch [System.Net.Http.HttpRequestException] {
        $responseProperty = $_.Exception.PSObject.Properties["Response"]
        if ($null -eq $responseProperty -or $null -eq $responseProperty.Value) { return $false }
        $status = [int]$responseProperty.Value.StatusCode
    }
    # All these local hardened endpoints require Entra authentication.
    return ($status -eq 401)
}

function Wait-HardenedMcp {
    param([string]$SelectedStep, [int]$TimeoutSeconds = 30)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        $state = Get-LauncherRuntimeState
        $listening = Assert-LauncherSafe -State $state -SelectedStep $SelectedStep
        if ($listening -and (Test-HardenedMcpReady)) { return }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    throw "The $SelectedStep MCP endpoint did not become ready within $TimeoutSeconds seconds. Check its server window. The UI was not started; no existing process was stopped."
}

function Start-HardenedUi {
    param([string]$SelectedStep)
    Push-Location $LauncherRepoRoot
    try {
        & (Join-Path $LauncherRepoRoot "start-local-ui.bat") $SelectedStep
        if ($LASTEXITCODE -ne 0) { throw "Streamlit exited with code $LASTEXITCODE for $SelectedStep." }
    }
    finally { Pop-Location }
}

function Invoke-HardenedLauncher {
    [CmdletBinding(SupportsShouldProcess)]
    param([switch]$List, [string]$Step)

    $versions = @(Get-HardenedVersions)
    if ($List) { return $versions }
    if ($Step) {
        $selected = Resolve-HardenedVersion -Versions $versions -Selection $Step
    }
    else {
        Write-Host "`nMidTownBank hardened versions (LOCAL SQLite + MCP)" -ForegroundColor Cyan
        $versions | Format-Table Number, Step, CanLaunch, Description -Wrap -AutoSize | Out-Host
        Write-Host "Step 92 is infrastructure only. Step 93 runs its legacy agent locally, not against Azure."
        Write-Host "No database seed, migration, reset, approval or process termination is performed."
        while ($true) {
            $choice = (Read-Host "`nEnter a step number/name, or Q to quit").Trim()
            if ($choice -match '^(?i:q|quit)$') { return }
            try {
                $selected = Resolve-HardenedVersion -Versions $versions -Selection $choice
                break
            }
            catch { Write-Warning $_.Exception.Message }
        }
    }

    foreach ($file in @(".venv\Scripts\python.exe", ".venv\Scripts\streamlit.exe", "start-local-mcp.bat", "start-local-ui.bat")) {
        if (-not (Test-Path -LiteralPath (Join-Path $LauncherRepoRoot $file) -PathType Leaf)) {
            throw "Required launcher dependency is missing: $file"
        }
    }
    $state = Get-LauncherRuntimeState
    $hasServer = Assert-LauncherSafe -State $state -SelectedStep $selected.Step
    Write-Host "`nSelected: $($selected.Step)" -ForegroundColor Cyan
    Write-Host "Use the step's documented explicit setup first if required; this launcher does not prepare the bank."
    if (-not $PSCmdlet.ShouldProcess($selected.Step, "Start/reuse matching local MCP and launch Streamlit on port 8501")) {
        return
    }
    if (-not $hasServer) {
        Write-Host "Starting its MCP server in a separate PowerShell window..."
        Start-HardenedMcpWindow -SelectedStep $selected.Step
    }
    else { Write-Host "Reusing the matching MCP server already on port 8000." }
    Wait-HardenedMcp -SelectedStep $selected.Step
    Write-Host "MCP is ready. Starting Streamlit; press Ctrl+C here to stop the UI."
    Write-Host "The MCP server remains in its own window; stop it there when finished."
    Start-HardenedUi -SelectedStep $selected.Step
}

if ($MyInvocation.InvocationName -ne ".") {
    Invoke-HardenedLauncher @PSBoundParameters
}
