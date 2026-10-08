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

$demoPassword = $env:WO_ACCESS_PASSWORD
if (-not $demoPassword) {
    $demoPassword = & $pythonPath -c "import secrets; print(secrets.token_urlsafe(20))"
    if ($LASTEXITCODE -ne 0 -or -not $demoPassword) {
        throw "No pude generar la contraseña temporal de la demo."
    }
}

$env:WO_PORT = "8055"
$env:WO_DATA_DB = Join-Path $projectRoot "data\campana_workover_external_demo.sqlite3"
$env:WO_DEMO_MODE = "1"
$env:WO_ACCESS_USER = "workover-demo"
$env:WO_ACCESS_PASSWORD = $demoPassword.Trim()
$env:WO_SQL_UID = ""
$env:WO_SQL_PWD = ""

Write-Host "Demo ficticia con acceso protegido."
Write-Host "Servidor local: http://localhost:8055"
Write-Host "Usuario: $env:WO_ACCESS_USER"
Write-Host "Contraseña temporal: $env:WO_ACCESS_PASSWORD"
Write-Host "Mantén esta ventana abierta. Comparte la contraseña solo con tu compañera."
& $pythonPath serve_dashboard.py
