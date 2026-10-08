$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$localPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
Set-Location -LiteralPath $projectRoot

if (Test-Path -LiteralPath $localPython) {
    $pythonPath = $localPython
} else {
    $pythonCommand = Get-Command "python.exe" -ErrorAction SilentlyContinue
    if ($null -eq $pythonCommand) {
        throw "No encontré Python. Instálalo o crea el entorno .venv del proyecto."
    }
    $pythonPath = $pythonCommand.Source
}

$env:WO_PORT = "8054"
$env:WO_DATA_DB = Join-Path $projectRoot "data\campana_workover_demo.sqlite3"
Write-Host "Instancia de prueba aislada: http://localhost:8054"
Write-Host "Base de prueba: $env:WO_DATA_DB"
Write-Host "Cierra con Ctrl+C; la base principal data\campana_workover.sqlite3 no se modifica."
& $pythonPath serve_dashboard.py
