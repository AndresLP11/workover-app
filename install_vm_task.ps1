$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$scriptPath = Join-Path $projectRoot "serve_dashboard.py"
$taskName = "CampanaWorkoverDashboard"
$port = 8053
if ($env:WO_PORT -match '^\d+$') { $port = [int]$env:WO_PORT }

if (-not (Test-Path -LiteralPath $scriptPath)) {
    throw "No se encuentra el servidor: $scriptPath"
}

$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (Test-Path -LiteralPath $venvPython) {
    $pythonPath = $venvPython
} else {
    $pythonCommand = Get-Command "python.exe" -ErrorAction Stop
    $pythonPath = $pythonCommand.Source
}

$existingTask = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($null -ne $existingTask) {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
}

$action = New-ScheduledTaskAction `
    -Execute $pythonPath `
    -Argument ('"{0}"' -f $scriptPath) `
    -WorkingDirectory $projectRoot
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Description "Servidor permanente del dashboard y registro Campaña Workover Castilla." `
    -Force | Out-Null

$firewallRule = Get-NetFirewallRule -DisplayName "Campana Workover Dashboard TCP $port" -ErrorAction SilentlyContinue
if ($null -eq $firewallRule) {
    New-NetFirewallRule `
        -DisplayName "Campana Workover Dashboard TCP $port" `
        -Direction Inbound `
        -Protocol TCP `
        -LocalPort $port `
        -Action Allow `
        -Profile Domain,Private | Out-Null
} else {
    Set-NetFirewallRule -DisplayName "Campana Workover Dashboard TCP $port" -Enabled True -Action Allow | Out-Null
}

Start-ScheduledTask -TaskName $taskName
Write-Host "Tarea $taskName instalada e iniciada."
Write-Host "URL para la red local: http://$([System.Net.Dns]::GetHostName()):$port"
Write-Host "Asegúrese de que Python y este proyecto sean accesibles para la cuenta SYSTEM."
