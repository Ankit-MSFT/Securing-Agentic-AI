[CmdletBinding()]
param(
    # Also build .func-app.zip, the file that is deployed to Azure.
    [switch]$Zip
)

# Builds .func-app/: the self-contained Function App folder (host.json plus only
# the server-side source) and, with -Zip, the deployment zip. Both are generated
# and git-ignored, and rebuilt from scratch each time. No settings or secrets
# are written into them: app settings live in the Function App itself.

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$src = (Resolve-Path (Join-Path $here '../../../..')).Path
$out = Join-Path $here '.func-app'
$zipPath = Join-Path $here '.func-app.zip'

if (Test-Path $out) {
    if ((Split-Path $out -Parent) -ne $here) { throw "Refusing to delete unexpected path: $out" }
    Remove-Item $out -Recurse -Force
}
New-Item -ItemType Directory -Path $out | Out-Null

function Copy-Source([string]$relative) {
    $target = Join-Path $out $relative
    New-Item -ItemType Directory -Path (Split-Path $target) -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $src $relative) -Destination $target
}

# Allow-list of source files: server side only (no UI, no tests, no databases, no seed data).
$step = 'agents/hardened/steps/step_93_remote_mcp'
$files = @(
    'agents/__init__.py',
    "$step/__init__.py", "$step/server.py", "$step/auth.py", "$step/audit.py",
    'bank/__init__.py', 'bank/models.py', 'bank/database.py',
    'bank/azure_sql_adapter.py', 'bank/mcp_server.py',
    'common/__init__.py', 'common/config.py', 'common/db_config.py',
    'common/trace.py', 'common/target.py'
)
foreach ($f in $files) { Copy-Source $f }

Copy-Item (Join-Path $here 'host.json') (Join-Path $out 'host.json')
Copy-Item (Join-Path $here 'start.py') (Join-Path $out 'start.py')
Copy-Item (Join-Path $here 'function-requirements.txt') (Join-Path $out 'requirements.txt')
# One catch-all HTTP function: the host forwards the raw request to the MCP server.
New-Item -ItemType Directory -Path (Join-Path $out 'mcp') | Out-Null
Copy-Item (Join-Path $here 'mcp/function.json') (Join-Path $out 'mcp/function.json')

if ($Zip) {
    # Written entry by entry with forward slashes: Windows PowerShell's
    # Compress-Archive can store backslashes, which a Linux host reads as part of the name.
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
    $archive = [System.IO.Compression.ZipFile]::Open($zipPath, 'Create')
    try {
        foreach ($file in Get-ChildItem $out -Recurse -File) {
            $entry = $file.FullName.Substring($out.Length + 1).Replace('\', '/')
            if ($entry -like 'local.settings*') { throw "Refusing to zip $entry" }
            [void][System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $file.FullName, $entry)
        }
    } finally { $archive.Dispose() }
    Write-Output "Deployment zip: $zipPath ($([math]::Round((Get-Item $zipPath).Length / 1KB)) KB)"
}

Write-Output "Function App folder: $out"
Write-Output ("Files: " + (Get-ChildItem $out -Recurse -File | Measure-Object).Count)
