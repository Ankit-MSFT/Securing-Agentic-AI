[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$sourceRoot = (Resolve-Path (Join-Path $PSScriptRoot '../../../..')).Path
$destination = Join-Path $PSScriptRoot '.local-functions'
if (Test-Path $destination) {
    throw 'Package directory already exists. Remove only the generated .local-functions directory before rebuilding; preserve local.settings.json separately if needed.'
}
$files = @(
    'agents/__init__.py',
    'agents/hardened/steps/step_01_authorization/auth.py',
    'agents/hardened/steps/step_03_remote_mcp/__init__.py',
    'agents/hardened/steps/step_03_remote_mcp/service.py',
    'agents/hardened/steps/step_03_remote_mcp/sql_store.py',
    'bank/__init__.py',
    'bank/models.py'
)
foreach ($relative in $files) {
    $target = Join-Path $destination $relative
    New-Item -ItemType Directory -Path (Split-Path $target) -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $sourceRoot $relative) -Destination $target
}
foreach ($name in @('function_app.py', 'host.json', 'requirements.txt')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination (Join-Path $destination $name)
}
Write-Output "Generated Function App package: $destination"
Write-Output 'Only allowlisted source files are included. No environment files, database files, tokens, or secrets are copied.'