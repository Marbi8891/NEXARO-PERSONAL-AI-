<#
.SYNOPSIS
  Acceso remoto privado a NEXARO mediante Tailscale Serve.

.DESCRIPTION
  check   Comprueba Tailscale, Serve/Funnel, puertos y configuración. No cambia nada.
  plan    Muestra los comandos de configuración sin ejecutarlos.
  enable  Publica el backend únicamente en la tailnet. Exige -Apply.
  disable Retira la publicación de Serve. Exige -Apply.

  No instala Tailscale, no inicia sesión, no abre puertos del router ni publica Ollama.
#>
[CmdletBinding()]
param(
    [ValidateSet('check', 'plan', 'enable', 'disable')]
    [string]$Action = 'check',
    [int]$LocalPort = 0,
    [string]$Backend = 'nexaro-backend',
    [string]$OllamaContainers = 'ollama,nexaro-ollama',
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'
$problems = 0

function Ok([string]$Message) {
    Write-Host "  OK    $Message"
}

function Warn([string]$Message) {
    Write-Host "  AVISO $Message" -ForegroundColor Yellow
}

function Bad([string]$Message) {
    Write-Host "  FALLO $Message" -ForegroundColor Red
    $script:problems++
}

function Get-Tailscale {
    $command = Get-Command tailscale -ErrorAction SilentlyContinue
    if ($command) {
        return $command.Source
    }

    $defaultPath = 'C:\Program Files\Tailscale\tailscale.exe'
    if (Test-Path -LiteralPath $defaultPath) {
        return $defaultPath
    }

    return $null
}

function Get-DnsName([string]$Executable) {
    $statusText = & $Executable status --json 2>$null | Out-String
    if ([string]::IsNullOrWhiteSpace($statusText)) {
        return $null
    }

    try {
        $status = $statusText | ConvertFrom-Json
    }
    catch {
        return $null
    }

    if ($null -eq $status -or $status.BackendState -ne 'Running') {
        return $null
    }

    return ([string]$status.Self.DNSName).TrimEnd('.')
}

$ts = Get-Tailscale

# Detecta el puerto publicado por Docker (8000 dentro del contenedor).
# Solo se acepta un enlace de loopback.
$backendPortBinding = (& docker port $Backend 8000/tcp 2>$null | Out-String).Trim()
if ($LocalPort -le 0) {
    if ($backendPortBinding -match '127\.0\.0\.1:(\d+)') {
        $LocalPort = [int]$Matches[1]
    }
    else {
        $LocalPort = 8001
    }
}

if ($Action -eq 'check') {
    Write-Host '==> Tailscale'
    if (-not $ts) {
        Bad 'Tailscale no está instalado (consulta REMOTE_ACCESS.md).'
    }
    else {
        Ok "Cliente: $ts"
        $dnsName = Get-DnsName $ts
        if (-not $dnsName) {
            Bad 'Tailscale no está conectado.'
        }
        else {
            Ok "Equipo en la tailnet: $dnsName"
            $serveStatus = (& $ts serve status 2>&1 | Out-String)
            if ($serveStatus -match '(?i)funnel on') {
                Bad 'Tailscale Funnel está activo. NEXARO no debe publicarse en Internet.'
            }
            elseif ($serveStatus -match "127\.0\.0\.1:$LocalPort|localhost:$LocalPort") {
                Ok "Serve publica 127.0.0.1:$LocalPort solo en la tailnet."
            }
            else {
                Warn 'Serve todavía no publica NEXARO.'
            }
        }
    }

    Write-Host '==> Puertos de Docker'
    $ports = (& docker port $Backend 2>$null | Out-String).Trim()
    if (-not $ports) {
        Warn "$Backend no está en marcha o no publica puertos."
    }
    elseif ($ports -match '0\.0\.0\.0|\[::\]|:::') {
        Bad "$Backend publica en todas las interfaces: $ports"
    }
    else {
        $bindings = $ports -split '\r?\n'
        $nonLoopback = @(
            $bindings | Where-Object { $_ -notmatch '->\s*127\.0\.0\.1:\d+\s*$' }
        )
        if ($nonLoopback.Count -gt 0) {
            Bad "$Backend publica en una dirección distinta de loopback: $ports"
        }
        else {
            Ok "$Backend solo en loopback: $($ports -replace '\r?\n', '; ')"
        }
    }

    foreach ($container in $OllamaContainers.Split(',')) {
        $ollamaPorts = (& docker port $container.Trim() 2>$null | Out-String).Trim()
        if ($ollamaPorts) {
            Bad "Ollama ($container) publica puertos en el host: $ollamaPorts"
        }
        else {
            Ok "Ollama ($container) no publica puertos."
        }
    }

    Write-Host '==> Configuración del backend'
    $envJson = & docker inspect -f '{{json .Config.Env}}' $Backend 2>$null
    if ($envJson) {
        $envVars = $envJson | ConvertFrom-Json
        $originEntry = $envVars | Where-Object { $_ -like 'ALLOWED_ORIGINS=*' } | Select-Object -First 1
        $secureEntry = $envVars | Where-Object { $_ -like 'COOKIE_SECURE=*' } | Select-Object -First 1
        $origins = if ($originEntry) { $originEntry.Substring('ALLOWED_ORIGINS='.Length) } else { '' }
        $secure = if ($secureEntry) { $secureEntry.Substring('COOKIE_SECURE='.Length) } else { '' }

        if ($origins -match 'https://[^,]+\.ts\.net') {
            Ok 'ALLOWED_ORIGINS incluye un origen HTTPS de Tailscale.'
        }
        else {
            Warn 'ALLOWED_ORIGINS no incluye https://<equipo>.<tailnet>.ts.net.'
        }

        if ($secure -eq 'true') {
            Ok 'COOKIE_SECURE=true'
        }
        else {
            Warn 'COOKIE_SECURE no es true; actívalo para sesiones HTTPS.'
        }
    }

    Write-Host ''
    if ($problems -eq 0) {
        Write-Host 'Sin problemas bloqueantes.'
        exit 0
    }

    Write-Host "$problems problemas." -ForegroundColor Red
    exit 1
}

$dnsName = if ($ts) { Get-DnsName $ts } else { $null }
$url = if ($dnsName) { "https://$dnsName" } else { 'https://<equipo>.<tailnet>.ts.net' }
$serveCommand = "tailscale serve --bg --https=443 http://127.0.0.1:$LocalPort"

if ($Action -eq 'plan') {
    @"
1. Instala Tailscale manualmente en Windows e inicia sesión.
2. Instala Tailscale en Android con la misma cuenta.
3. Activa MagicDNS y HTTPS Certificates en la consola de Tailscale.
4. Publica el backend solo dentro de la tailnet:
   $serveCommand
5. En .env configura:
   ALLOWED_ORIGINS=$url,http://127.0.0.1:$LocalPort,http://localhost:$LocalPort
   COOKIE_SECURE=true
   Después recrea el backend: docker compose up -d --no-deps backend
6. Comprueba el estado: pwsh -File .\scripts\remote_access.ps1 check
7. En la app Android nativa de NEXARO configura esta dirección HTTPS como servidor.
"@ | Write-Host
    exit 0
}

if (-not $Apply) {
    throw "La acción '$Action' cambia la configuración de Tailscale. Repite con -Apply."
}
if (-not $ts) {
    throw 'Tailscale no está instalado.'
}
if (-not $dnsName) {
    throw 'Tailscale no está conectado.'
}

if ($Action -eq 'enable') {
    $backendPorts = (& docker port $Backend 8000/tcp 2>$null | Out-String).Trim()
    if (-not $backendPorts) {
        throw "$Backend no publica el puerto 8000. Inicia NEXARO antes de activar el acceso remoto."
    }
    if ($backendPorts -match '0\.0\.0\.0|\[::\]|:::') {
        throw "$Backend está publicado en todas las interfaces. Se exige 127.0.0.1; Serve no se activará."
    }
    if ($backendPorts -notmatch "(^|\r?\n)127\.0\.0\.1:$LocalPort($|\r?\n)") {
        throw "El puerto detectado ($backendPorts) no coincide con 127.0.0.1:$LocalPort."
    }

    foreach ($container in $OllamaContainers.Split(',')) {
        $ollamaPorts = (& docker port $container.Trim() 2>$null | Out-String).Trim()
        if ($ollamaPorts) {
            throw "Ollama ($container) publica puertos en el host ($ollamaPorts). Retira esa publicación antes de activar Serve."
        }
    }

    $serveStatus = (& $ts serve status 2>&1 | Out-String)
    if ($serveStatus -match '(?i)funnel on') {
        throw 'Funnel está activo. Desactívalo antes; NEXARO no se publica en Internet.'
    }

    & $ts serve --bg --https=443 "http://127.0.0.1:$LocalPort"
    if ($LASTEXITCODE -ne 0) {
        throw 'tailscale serve falló.'
    }

    Write-Host "Publicado solo en tu tailnet: $url"
    Write-Host 'Configura ALLOWED_ORIGINS y COOKIE_SECURE=true en .env.'
}
elseif ($Action -eq 'disable') {
    & $ts serve --https=443 off
    if ($LASTEXITCODE -ne 0) {
        throw 'No se pudo retirar la publicación.'
    }

    Write-Host 'Publicación de Tailscale Serve retirada.'
}
