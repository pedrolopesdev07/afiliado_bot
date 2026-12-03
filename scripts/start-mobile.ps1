$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    $candidate = Get-NetIPConfiguration | Where-Object {
        $_.IPv4DefaultGateway -and $_.NetProfile.NetworkCategory -eq 'Private'
    } | Sort-Object { $_.NetIPv4Interface.InterfaceMetric } | Select-Object -First 1
    if (-not $candidate) { throw 'Conecte o computador a sua rede privada.' }
    $env:FRONTEND_BIND = $candidate.IPv4Address[0].IPAddress
    docker compose up -d --build postgres redis backend controller frontend
    if ($LASTEXITCODE -ne 0) { throw 'O Docker não conseguiu iniciar o painel.' }
    Write-Output "Celular na mesma rede: http://${env:FRONTEND_BIND}:3000/login"
} finally {
    Pop-Location
}
