$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)

function Get-PrivateIpv4 {
    $config = Get-NetIPConfiguration |
        Where-Object { $_.IPv4DefaultGateway -and $_.IPv4Address } |
        Sort-Object { $_.NetIPv4Interface.InterfaceMetric } |
        Select-Object -First 1
    if ($config) { return $config.IPv4Address[0].IPAddress }
    return '127.0.0.1'
}

# Docker Desktop may still be starting when Windows launches this task.
$docker = Get-Command docker -ErrorAction SilentlyContinue
if (-not $docker) { throw 'Docker CLI não encontrado.' }
$null = docker info 2>&1
if ($LASTEXITCODE -ne 0) {
    $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (Test-Path $desktop) { Start-Process -FilePath $desktop }
    $deadline = (Get-Date).AddMinutes(3)
    do {
        Start-Sleep -Seconds 5
        $null = docker info 2>&1
        $ready = ($LASTEXITCODE -eq 0)
    } while (-not $ready -and (Get-Date) -lt $deadline)
    if (-not $ready) { throw 'Docker Desktop não ficou pronto a tempo.' }
}

$privateIpv4 = Get-PrivateIpv4
# Bind on every local interface so localhost and the phone can both connect.
# Windows Firewall still controls access from outside the machine.
$env:FRONTEND_BIND = '0.0.0.0'
docker compose up -d
if ($LASTEXITCODE -ne 0) { throw 'O Docker não conseguiu iniciar o OfertaBot.' }
Write-Output "OfertaBot iniciado. Acesso local: http://localhost:3000/login"
Write-Output "Acesso na rede local: http://${privateIpv4}:3000/login"
