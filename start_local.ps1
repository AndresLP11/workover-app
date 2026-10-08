$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$localPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
Set-Location -LiteralPath $projectRoot

if (Test-Path -LiteralPath $localPython) {
    & $localPython -c "import sys" *> $null
    if ($LASTEXITCODE -eq 0) {
        $pythonPath = $localPython
    } else {
        Write-Warning "El entorno .venv copiado no funciona en este equipo; se buscará el Python instalado localmente."
    }
}

if (-not $pythonPath) {
    $pythonCommand = Get-Command "python.exe" -ErrorAction SilentlyContinue
    if ($null -eq $pythonCommand) {
        throw "No encontré Python. Solicita a TI una instalación aprobada para este equipo."
    }
    $pythonPath = $pythonCommand.Source
}

& $pythonPath -c "import pandas, openpyxl" *> $null
if ($LASTEXITCODE -ne 0) {
    throw "A este Python le faltan pandas y/o openpyxl. Consulta en README.md cómo instalarlos desde los paquetes incluidos, si las políticas de tu empresa lo permiten."
}

& $pythonPath serve_dashboard.py
