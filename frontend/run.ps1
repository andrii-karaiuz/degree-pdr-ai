param([ValidateSet('dev','build','test','preview')][string]$Task = 'dev')
$ErrorActionPreference = 'Stop'
$projectDirectory = Split-Path -Parent $PSScriptRoot
$portableNode = Join-Path $projectDirectory 'database/generated/frontend-tools/node-v24.22.3-win-x64'
$previousPath = $env:PATH
Push-Location $PSScriptRoot
try {
    if (Test-Path -LiteralPath (Join-Path $portableNode 'node.exe')) { $env:PATH = "$portableNode;$env:PATH" }
    if (-not (Get-Command node.exe -ErrorAction SilentlyContinue)) { throw 'Install Node.js LTS, then run this command again.' }
    & npm.cmd run $Task
    exit $LASTEXITCODE
} finally {
    $env:PATH = $previousPath
    Pop-Location
}
