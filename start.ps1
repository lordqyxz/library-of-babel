# Run this script from PowerShell. The server and model bind only to loopback.
param(
    [int] $Port = 8766,
    [string] $Models = 'D:\ollama\models',
    [switch] $NoBrowser
)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = 'python'
    if (Test-Path -LiteralPath '.venv\Scripts\python.exe' -PathType Leaf) {
        $python = '.venv\Scripts\python.exe'
    }
    $options = @('-m', 'lab', '--port', $Port)
    if ($Models -and (Test-Path -LiteralPath $Models -PathType Container)) {
        $options += @('--models', $Models)
    }
    if (-not $NoBrowser) { $options += '--open' }
    & $python @options
} finally {
    Pop-Location
}
