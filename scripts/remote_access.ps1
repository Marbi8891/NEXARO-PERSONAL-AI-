<#
.SYNOPSIS
  Acceso remoto PRIVADO a NEXARO con Tailscale Serve (REMOTE_ACCESS.md, ADR-0053).

.DESCRIPTION
  check          (por defecto) Solo lee: Tailscale instalado y conectado, Serve/Funnel, puertos
                 de NEXARO y Ollama, y configuración de orígenes y cookies. No cambia nada.
  plan           Muestra los comandos exactos que habría que ejecutar, sin ejecutarlos.
  snapshot       Solo lee y escribe el estado real en <OutDir>\status.json para el Control Center
                 (NEXARO Private Network). Lo lanza la tarea programada cada minuto.
  enable         Publica NEXARO SOLO dentro de tu tailnet (Tailscale Serve, HTTPS). Exige -Apply.
                 Nunca usa Funnel (Internet) y se niega si Funnel está activo.
  disable        Retira la publicación de Serve. Exige -Apply.
  install-task   Programa «snapshot» cada minuto (Programador de tareas). Sin -Apply solo lo muestra.
  uninstall-task Quita esa tarea. Exige -Apply.

  El puerto de NEXARO no se supone: se lee del contenedor nexaro-backend (docker port), después de
  NEXARO_PORT en .env y, si no hay nada, 8001. -LocalPort lo fija a mano.

  No instala Tailscale, no inicia sesión, no abre puertos del router ni toca Ollama. Las operaciones
  que cambian algo quedan en <OutDir>\operations.jsonl.

.EXAMPLE
  pwsh -File .\scripts\remote_access.ps1 check
.EXAMPLE
  pwsh -File .\scripts\remote_access.ps1 install-task -Apply
.EXAMPLE
  pwsh -File .\scripts\remote_access.ps1 enable -Apply
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('check', 'plan', 'snapshot', 'enable', 'disable', 'install-task', 'uninstall-task')]
    [string]$Action = 'check',
    [ValidateRange(0, 65535)][int]$LocalPort = 0,
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$')][string]$Backend = 'nexaro-backend',
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_.,-]{0,200}$')][string]$OllamaContainers = 'ollama,nexaro-ollama',
    [string]$OutDir = '',
    [ValidateRange(1, 60)][int]$IntervalMinutes = 1,
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$TaskName = 'NEXARO Network Snapshot'
$SchemaVersion = 1
$MaxPeers = 200
$problems = 0
function Ok([string]$m) { Write-Host "  OK    $m" }
function Warn([string]$m) { Write-Host "  AVISO $m" -ForegroundColor Yellow }
function Bad([string]$m) { Write-Host "  FALLO $m" -ForegroundColor Red; $script:problems++ }

function Resolve-OutDir {
    if ($OutDir) { return $OutDir }
    if ($env:NEXARO_NETWORK_ROOT) { return $env:NEXARO_NETWORK_ROOT }
    $base = if ($env:USERPROFILE) { $env:USERPROFILE } else { $HOME }
    return (Join-Path $base 'NEXARO-Network')
}

function Get-Tailscale {
    $cmd = Get-Command tailscale -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    $default = 'C:\Program Files\Tailscale\tailscale.exe'
    if (Test-Path -LiteralPath $default) { return $default }
    return $null
}

# Comandos externos siempre con argumentos separados (nunca una cadena que interprete un shell).
function Invoke-Native([string]$exe, [string[]]$arguments) {
    if (-not $exe) { return $null }
    try { $out = & $exe @arguments 2>$null | Out-String } catch { return $null }
    if ($LASTEXITCODE -ne 0) { return $null }
    return $out.Trim()
}

function Get-Docker {
    $cmd = Get-Command docker -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    return $null
}

function Get-TsJson([string]$ts, [string[]]$arguments) {
    $text = Invoke-Native $ts $arguments
    if (-not $text) { return $null }
    try { return $text | ConvertFrom-Json -Depth 32 } catch { return $null }
}

function Get-DnsName([string]$ts) {
    $status = Get-TsJson $ts @('status', '--json')
    if ($null -eq $status -or $status.BackendState -ne 'Running') { return $null }
    return ([string]$status.Self.DNSName).TrimEnd('.')
}

# Puerto real de NEXARO: el que publica nexaro-backend; si no, NEXARO_PORT de .env; si no, 8001.
function Get-NexaroPort {
    if ($LocalPort -gt 0) { return [ordered]@{ port = $LocalPort; source = 'parametro' } }
    $ports = Invoke-Native (Get-Docker) @('port', $Backend, '8000')
    if ($ports -and $ports -match '127\.0\.0\.1:(\d+)') { return [ordered]@{ port = [int]$Matches[1]; source = 'docker' } }
    $envFile = Join-Path $RepoRoot '.env'
    if (Test-Path -LiteralPath $envFile) {
        $hit = Select-String -LiteralPath $envFile -Pattern '^\s*NEXARO_PORT\s*=\s*(\d{1,5})\s*$' | Select-Object -First 1
        if ($hit) { return [ordered]@{ port = [int]$hit.Matches[0].Groups[1].Value; source = '.env' } }
    }
    return [ordered]@{ port = 8001; source = 'por defecto' }
}

function Get-ServeState([string]$ts) {
    $state = [ordered]@{ available = $false; targets = @(); funnel_hosts = @() }
    $serve = Get-TsJson $ts @('serve', 'status', '--json')
    if ($null -eq $serve) { return $state }
    $state.available = $true
    $targets = @()
    if ($serve.Web) {
        foreach ($hostPort in $serve.Web.PSObject.Properties) {
            if (-not $hostPort.Value.Handlers) { continue }
            foreach ($handler in $hostPort.Value.Handlers.PSObject.Properties) {
                $targets += [ordered]@{ host = [string]$hostPort.Name; path = [string]$handler.Name; proxy = [string]$handler.Value.Proxy }
            }
        }
    }
    $funnel = @()
    if ($serve.AllowFunnel) {
        foreach ($entry in $serve.AllowFunnel.PSObject.Properties) { if ($entry.Value -eq $true) { $funnel += [string]$entry.Name } }
    }
    $state.targets = $targets
    $state.funnel_hosts = $funnel
    return $state
}

function Format-Time($value) {
    if ($null -eq $value) { return $null }
    [datetime]$date = [datetime]::MinValue
    if ($value -is [datetime]) { $date = $value } elseif (-not [datetime]::TryParse([string]$value, [ref]$date)) { return $null }
    if ($date.Year -le 1) { return $null }  # 0001-01-01: Tailscale no lo sabe
    return $date.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
}

# Solo los campos que muestra el panel: sin claves ni identidades de usuario.
function ConvertTo-Device($node, [bool]$isSelf) {
    return [ordered]@{
        name      = [string]$node.HostName
        dns_name  = ([string]$node.DNSName).TrimEnd('.')
        ips       = @($node.TailscaleIPs | Where-Object { $_ } | ForEach-Object { [string]$_ })
        os        = [string]$node.OS
        online    = [bool]$node.Online
        last_seen = Format-Time $node.LastSeen
        is_self   = $isSelf
        exit_node = [bool]$node.ExitNode
        tags      = @($node.Tags | Where-Object { $_ } | ForEach-Object { [string]$_ })
    }
}

function Get-BackendEnv {
    # ALLOWED_ORIGINS, COOKIE_SECURE y el origen de las passkeys (ADR-0056) con los que corre el
    # backend (no los del .env sin aplicar).
    $docker = Get-Docker
    if (-not $docker) { return $null }
    $envJson = Invoke-Native $docker @('inspect', '-f', '{{json .Config.Env}}', $Backend)
    if (-not $envJson) { return $null }
    $envVars = $envJson | ConvertFrom-Json
    return @{
        origins = [string](($envVars | Where-Object { $_ -like 'ALLOWED_ORIGINS=*' }) -split '=', 2)[1]
        secure  = [string](($envVars | Where-Object { $_ -like 'COOKIE_SECURE=*' }) -split '=', 2)[1]
        rpId    = [string](($envVars | Where-Object { $_ -like 'IAM_WEBAUTHN_RP_ID=*' }) -split '=', 2)[1]
    }
}

function Test-Http([string]$url, [int]$timeout) {
    $watch = [Diagnostics.Stopwatch]::StartNew()
    try {
        $response = Invoke-WebRequest -Uri $url -TimeoutSec $timeout -MaximumRedirection 0 -SkipHttpErrorCheck -UseBasicParsing
        return [ordered]@{ url = $url; ok = ($response.StatusCode -eq 200); status = [int]$response.StatusCode; ms = $watch.ElapsedMilliseconds; error = $null }
    } catch {
        return [ordered]@{ url = $url; ok = $false; status = $null; ms = $watch.ElapsedMilliseconds; error = ([string]$_.Exception.Message).Split("`n")[0] }
    }
}

function New-Snapshot {
    $ts = Get-Tailscale
    $docker = Get-Docker
    $port = Get-NexaroPort
    $backendPorts = @()
    $published = Invoke-Native $docker @('port', $Backend)
    if ($published) { $backendPorts = @($published -split "`r?`n" | Where-Object { $_ }) }
    $loopbackOnly = $backendPorts.Count -gt 0 -and -not ($backendPorts | Where-Object { $_ -match '0\.0\.0\.0|\[::\]|:::' })
    $controller = Invoke-Native $docker @('port', 'nexaro-controller')
    $controllerPorts = @()
    if ($controller) { $controllerPorts = @($controller -split "`r?`n" | Where-Object { $_ }) }
    $ollama = @()
    foreach ($name in ($OllamaContainers.Split(',') | Where-Object { $_ })) {
        $p = Invoke-Native $docker @('port', $name.Trim())
        $ollama += [ordered]@{ name = $name.Trim(); published = [bool]$p; ports = [string]$p }
    }

    $tailscale = [ordered]@{
        installed = [bool]$ts; version = $null; backend_state = $null; magic_dns_suffix = $null
        cert_domains = @(); health = @(); self = $null; peers = @(); peers_truncated = $false
    }
    $serve = [ordered]@{ available = $false; targets = @(); funnel_hosts = @() }
    $checks = [ordered]@{ dns = $null; https = $null }
    if ($ts) {
        $status = Get-TsJson $ts @('status', '--json')
        if ($status) {
            $tailscale.version = [string]$status.Version
            $tailscale.backend_state = [string]$status.BackendState
            $tailscale.magic_dns_suffix = [string]$status.MagicDNSSuffix
            $tailscale.cert_domains = @($status.CertDomains | Where-Object { $_ } | ForEach-Object { [string]$_ })
            $tailscale.health = @($status.Health | Where-Object { $_ } | ForEach-Object { [string]$_ })
            if ($status.Self) { $tailscale.self = ConvertTo-Device $status.Self $true }
            if ($status.Peer) {
                $nodes = @($status.Peer.PSObject.Properties | ForEach-Object { $_.Value })
                $tailscale.peers_truncated = $nodes.Count -gt $MaxPeers
                $tailscale.peers = @($nodes | Select-Object -First $MaxPeers | ForEach-Object { ConvertTo-Device $_ $false })
            }
        }
        if ($tailscale.backend_state -eq 'Running') {
            $serve = Get-ServeState $ts
            $dns = if ($tailscale.self) { $tailscale.self.dns_name } else { '' }
            if ($dns) {
                try {
                    $addresses = @([System.Net.Dns]::GetHostAddresses($dns) | ForEach-Object { $_.IPAddressToString })
                    $checks.dns = [ordered]@{ name = $dns; resolved = $addresses.Count -gt 0; addresses = $addresses; error = $null }
                } catch {
                    $checks.dns = [ordered]@{ name = $dns; resolved = $false; addresses = @(); error = ([string]$_.Exception.Message).Split("`n")[0] }
                }
                if ($serve.targets.Count -gt 0) { $checks.https = Test-Http "https://$dns/api/health/live" 8 }
            }
        }
    }

    return [ordered]@{
        schema       = $SchemaVersion
        generated_at = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
        agent        = [ordered]@{ host = [Environment]::MachineName; interval_minutes = $IntervalMinutes }
        nexaro       = [ordered]@{
            port = $port.port; port_source = $port.source; backend = $Backend
            backend_ports = $backendPorts; backend_loopback_only = $loopbackOnly
            controller_ports = $controllerPorts
            health = Test-Http "http://127.0.0.1:$($port.port)/api/health/live" 5
        }
        ollama       = $ollama
        docker       = [ordered]@{ available = [bool]$docker }
        tailscale    = $tailscale
        serve        = $serve
        checks       = $checks
    }
}

function Save-Snapshot($snapshot) {
    $dir = Resolve-OutDir
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $tmp = Join-Path $dir (".status.{0}.tmp" -f [guid]::NewGuid().ToString('N'))
    $snapshot | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $tmp -Encoding utf8NoBOM
    Move-Item -LiteralPath $tmp -Destination (Join-Path $dir 'status.json') -Force
    return (Join-Path $dir 'status.json')
}

function Write-Operation([string]$operation, [string]$result, [string]$detail) {
    $dir = Resolve-OutDir
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $line = [ordered]@{
        ts = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ'); action = $operation
        result = $result; detail = $detail; host = [Environment]::MachineName
    } | ConvertTo-Json -Compress
    Add-Content -LiteralPath (Join-Path $dir 'operations.jsonl') -Value $line -Encoding utf8NoBOM
}

if ($Action -eq 'snapshot') {
    $path = Save-Snapshot (New-Snapshot)
    Write-Host "Estado guardado en $path"
    exit 0
}

$ts = Get-Tailscale
$port = Get-NexaroPort
$LocalPortReal = $port.port

if ($Action -eq 'check') {
    Write-Host "==> Puerto de NEXARO: 127.0.0.1:$LocalPortReal ($($port.source))"
    Write-Host '==> Tailscale'
    if (-not $ts) { Bad 'Tailscale no está instalado (instalación manual: REMOTE_ACCESS.md, paso 1)' } else {
        Ok "cliente: $ts"
        $dns = Get-DnsName $ts
        if (-not $dns) { Bad 'Tailscale no está conectado (tailscale up / iniciar sesión en la app)' } else {
            Ok "este equipo en la tailnet: $dns"
            $serve = Get-ServeState $ts
            $mine = @($serve.targets | Where-Object { $_.proxy -match "^https?://(127\.0\.0\.1|localhost):$LocalPortReal/?$" })
            if ($serve.funnel_hosts.Count -gt 0) { Bad "Tailscale FUNNEL está activo ($($serve.funnel_hosts -join ', ')): NEXARO estaría en Internet. Desactívalo: tailscale funnel reset" }
            elseif ($mine.Count -gt 0) { Ok "Serve publica 127.0.0.1:$LocalPortReal solo en la tailnet: https://$dns" }
            elseif ($serve.targets.Count -gt 0) { Bad "Serve publica otro destino: $(($serve.targets | ForEach-Object { $_.proxy }) -join ', ')" }
            else { Warn 'Serve no publica NEXARO todavía (acción enable)' }
        }
    }

    Write-Host '==> Puertos de Docker'
    $docker = Get-Docker
    $ports = Invoke-Native $docker @('port', $Backend)
    if (-not $ports) { Warn "$Backend no está en marcha o no publica puertos" }
    elseif ($ports -match '0\.0\.0\.0|\[::\]|:::') { Bad "$Backend publica en todas las interfaces: $ports" }
    else { Ok "$Backend solo en loopback: $($ports -replace "`r?`n", '; ')" }
    foreach ($o in $OllamaContainers.Split(',')) {
        $op = Invoke-Native $docker @('port', $o.Trim())
        if ($op) { Bad "Ollama ($o) publica puertos en el host: $op" } else { Ok "Ollama ($o) no publica puertos" }
    }

    Write-Host '==> Configuración del backend'
    $cfg = Get-BackendEnv
    if ($cfg) {
        $origins = $cfg.origins
        $secure = $cfg.secure
        if ($origins -match 'https://[^,]+\.ts\.net') { Ok 'ALLOWED_ORIGINS incluye la URL de Tailscale' } else { Warn 'ALLOWED_ORIGINS no incluye https://<equipo>.<tailnet>.ts.net: el login remoto dará 403' }
        if ($secure -eq 'true') { Ok 'COOKIE_SECURE=true' } else { Warn 'COOKIE_SECURE no es true (recomendado al usar HTTPS de Tailscale)' }
        if ($cfg.rpId -match '\.ts\.net$') { Ok "Passkeys ligadas a $($cfg.rpId)" } else { Warn "IAM_WEBAUTHN_RP_ID=$($cfg.rpId): las passkeys no funcionarán en la URL de Tailscale (paso 6)" }
    }
    Write-Host ''
    if ($problems -eq 0) { Write-Host 'Sin problemas bloqueantes.'; exit 0 }
    Write-Host "$problems problemas" -ForegroundColor Red
    exit 1
}

$dnsName = if ($ts) { Get-DnsName $ts } else { $null }
$url = if ($dnsName) { "https://$dnsName" } else { 'https://<equipo>.<tailnet>.ts.net' }
$serveCmd = "tailscale serve --bg --https=443 http://127.0.0.1:$LocalPortReal"
$envFile = Join-Path $RepoRoot '.env'
$composeFile = Join-Path $RepoRoot 'compose.yaml'

if ($Action -eq 'plan') {
    @"
Puerto de NEXARO detectado: 127.0.0.1:$LocalPortReal ($($port.source)).
1. (manual) Instala Tailscale para Windows desde https://tailscale.com/download e inicia sesión.
2. (manual) Instala Tailscale en Android (Google Play) con la MISMA cuenta.
3. En la consola de Tailscale: activa MagicDNS y HTTPS Certificates (DNS > HTTPS).
4. Programa el estado para el Control Center (sin -Apply solo lo muestra):
     pwsh -File "$PSCommandPath" install-task -Apply
5. Publica NEXARO solo en la tailnet:
     pwsh -File "$PSCommandPath" enable -Apply
   (equivale a: $serveCmd)
6. En $($envFile):
     ALLOWED_ORIGINS=$url,http://127.0.0.1:$LocalPortReal,http://localhost:$LocalPortReal
     COOKIE_SECURE=true
     IAM_WEBAUTHN_RP_ID=$(if ($dnsName) { $dnsName } else { '<equipo>.<tailnet>.ts.net' })
     IAM_WEBAUTHN_ORIGIN=$url
   (las passkeys registradas con localhost dejan de servir: ten TOTP o códigos de recuperación)
   y recrea el backend:  docker compose -f "$composeFile" up -d --build --no-deps backend
7. Comprueba:  pwsh -File "$PSCommandPath" check
8. Desde Android (Tailscale conectado): abre $url en Chrome > menú > Instalar aplicación.
"@ | Write-Host
    exit 0
}

if ($Action -eq 'install-task' -or $Action -eq 'uninstall-task') {
    if (-not $IsWindows) { throw 'La tarea programada solo existe en Windows' }
    $dir = Resolve-OutDir
    $pwshExe = (Get-Process -Id $PID).Path
    $arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -File `"$PSCommandPath`" snapshot -OutDir `"$dir`" -IntervalMinutes $IntervalMinutes"
    if ($Action -eq 'install-task') {
        Write-Host "Tarea: $TaskName (cada $IntervalMinutes min, usuario $env:USERNAME, sin ventana)"
        Write-Host "  $pwshExe $arguments"
        if (-not $Apply) { Write-Host 'Solo se muestra. Para crearla: repite con -Apply'; exit 0 }
        try {
            $taskAction = New-ScheduledTaskAction -Execute $pwshExe -Argument $arguments -WorkingDirectory $RepoRoot
            $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes)
            $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
            $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
            Register-ScheduledTask -TaskName $TaskName -Action $taskAction -Trigger $trigger -Principal $principal -Settings $settings -Description 'Estado de Tailscale para el Control Center de NEXARO (solo lectura)' -Force | Out-Null
            Save-Snapshot (New-Snapshot) | Out-Null
            Write-Operation 'install-task' 'ok' "cada $IntervalMinutes min"
            Write-Host "Tarea creada. Estado inicial en $(Join-Path $dir 'status.json')"
        } catch { Write-Operation 'install-task' 'error' ([string]$_.Exception.Message); throw }
        exit 0
    }
    if (-not $Apply) { throw "La acción '$Action' cambia el Programador de tareas: repítela con -Apply" }
    try {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Operation 'uninstall-task' 'ok' ''
        Write-Host 'Tarea retirada. El Control Center mostrará el último estado como antiguo.'
    } catch { Write-Operation 'uninstall-task' 'error' ([string]$_.Exception.Message); throw }
    exit 0
}

if (-not $Apply) { throw "La acción '$Action' cambia la configuración de Tailscale: repítela con -Apply" }
if (-not $ts) { throw 'Tailscale no está instalado' }
if (-not $dnsName) { throw 'Tailscale no está conectado' }

if ($Action -eq 'enable') {
    try {
        $serve = Get-ServeState $ts
        if ($serve.funnel_hosts.Count -gt 0) { throw 'Funnel está activo: desactívalo antes (tailscale funnel reset). NEXARO no se publica en Internet.' }
        # Antes de publicar: el puerto es de nexaro-backend y responde. Evita publicar otro servicio.
        if ($port.source -notin @('docker', 'parametro')) { throw "No se pudo confirmar en Docker que $Backend publica 127.0.0.1:$LocalPortReal. Arráncalo o indica -LocalPort." }
        $health = Test-Http "http://127.0.0.1:$LocalPortReal/api/health/live" 5
        if (-not $health.ok) { throw "NEXARO no responde en 127.0.0.1:$($LocalPortReal): no se publica nada" }
        & $ts serve --bg --https=443 "http://127.0.0.1:$LocalPortReal"
        if ($LASTEXITCODE -ne 0) { throw 'tailscale serve falló' }
        Write-Operation 'enable' 'ok' "https://$dnsName -> 127.0.0.1:$LocalPortReal"
    } catch { Write-Operation 'enable' 'error' ([string]$_.Exception.Message); throw }
    Save-Snapshot (New-Snapshot) | Out-Null
    Write-Host "Publicado solo en tu tailnet: $url"
    $cfg = Get-BackendEnv
    $listed = $cfg -and ($cfg.origins.Split(',') | ForEach-Object { $_.Trim().TrimEnd('/') }) -contains $url
    if (-not $listed -or $cfg.secure -ne 'true') {
        Write-Host 'Falta en el backend: la URL en ALLOWED_ORIGINS y COOKIE_SECURE=true (plan, paso 6).'
    }
} elseif ($Action -eq 'disable') {
    try {
        & $ts serve --https=443 off
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo retirar la publicación' }
        Write-Operation 'disable' 'ok' ''
    } catch { Write-Operation 'disable' 'error' ([string]$_.Exception.Message); throw }
    Save-Snapshot (New-Snapshot) | Out-Null
    Write-Host 'Publicación de Tailscale Serve retirada. El acceso local sigue igual.'
}
