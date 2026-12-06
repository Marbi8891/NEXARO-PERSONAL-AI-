<#
.SYNOPSIS
  Compara la latencia de conversación de dos imágenes de NEXARO contra el Ollama REAL, con datos
  temporales.

.DESCRIPTION
  Para cada imagen arranca un contenedor temporal (127.0.0.1:<Port>, endurecido como en
  compose.yaml) sobre un volumen temporal nuevo, crea un usuario de prueba y mantiene UNA
  conversación de <Turns> turnos con el router («Según la tarea»), alternando preguntas de código
  y generales. Por turno anota el tiempo total y, desde la base temporal, la carga del modelo, la
  lectura del prompt (tiempo hasta la primera palabra) y la generación.

  No toca nexaro-personal-ai_nexaro_data ni el contenedor nexaro-backend. Borra solo lo que crea
  (etiqueta nexaro.test=<id>). Usa el mismo Ollama que tu NEXARO: no lo uses mientras dure.

.EXAMPLE
  pwsh -File .\scripts\bench_conversation_isolated.ps1 -Images nexaro-personal-ai-backend:bench-main,nexaro-personal-ai-backend:bench-ab
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string[]]$Images,
    [string]$Network = 'ollama-local_default',
    [string]$Model = 'qwen2.5:3b',
    [int]$Port = 8095,
    [int]$Turns = 14,
    [int]$WarmupTurns = 5,
    [int]$HistoryChars = 3000,
    [int]$OutputTokens = 80,
    [int]$TimeoutSeconds = 600
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'backup\common.ps1')

# Con `pwsh -File`, «-Images a,b» llega como UNA cadena: se separa aquí por comas.
$Images = @($Images | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
if (-not $Images.Count) { throw 'Indica al menos una imagen con -Images' }

# Preguntas sintéticas: alternan código y temas generales para que el router cambie de modelo
# si no lo fija. Sin datos personales.
$questions = @(
    'Tengo un script de Python que lee un CSV con pandas y tarda mucho con archivos grandes. ¿Qué cambiarías para que use menos memoria? Responde en pocas líneas.',
    '¿Qué ventajas tiene planificar la semana el domingo por la tarde frente a hacerlo cada mañana? Dame una respuesta breve.',
    'En JavaScript, ¿cuál es la diferencia práctica entre let y const dentro de un bucle for? Explícalo con un ejemplo corto.',
    'Estoy preparando una reunión con un proveedor para renegociar plazos de entrega. ¿Qué tres puntos llevarías preparados?',
    '¿Cómo depurarías una función de Python que a veces devuelve None sin lanzar ningún error? Indica los pasos en orden.',
    'Resume en pocas frases qué conviene revisar antes de firmar un contrato de alquiler de vivienda.',
    'Escribe una función en Python que reciba una lista de números y devuelva la mediana sin usar librerías externas.',
    '¿Qué hábitos ayudan a mantener la concentración al estudiar en casa durante varias horas seguidas?',
    'Tengo un error de SQL: column ambiguous en un JOIN entre pedidos y clientes. ¿Cuál es la causa habitual y cómo se corrige?',
    'Dame ideas para organizar una pequeña biblioteca personal de unos trescientos libros en un piso pequeño.',
    'En Docker, ¿por qué conviene ejecutar el proceso de la aplicación con un usuario que no sea root? Respuesta breve.',
    '¿Qué diferencias hay entre un presupuesto mensual por categorías y la regla del cincuenta, treinta, veinte?',
    'Revisa esta idea: guardar contraseñas cifradas con AES en la base de datos de una aplicación web. ¿Es correcto? ¿Qué harías en su lugar?',
    'Propón un plan sencillo de tres semanas para empezar a correr desde cero, con dos o tres salidas por semana.',
    'En Git, ¿cómo deshago el último commit local manteniendo los cambios en el directorio de trabajo?',
    '¿Qué preguntas harías en una primera conversación con un posible cliente que quiere una página web para su negocio?'
)
if ($Turns -gt $questions.Count) { throw "Turns no puede ser mayor que $($questions.Count)" }

$seed = @'
import sys
from pathlib import Path
from nexaro_core.database import Database
from nexaro_core.identity import create_user
with Database(Path("/data/nexaro.db")).connect() as c:
    uid = create_user(c, sys.argv[1], sys.argv[2], approved=True)
    c.execute("UPDATE users SET role = 'admin' WHERE id = ?", (uid,))
'@
$usage = @'
import json, sqlite3
db = sqlite3.connect("file:/data/nexaro.db?mode=ro", uri=True)
rows = db.execute("SELECT model, status, input_tokens, output_tokens, load_ms, prompt_eval_ms, generation_ms FROM model_usage ORDER BY rowid").fetchall()
print(json.dumps(rows))
'@

function Assert-PortFree([int]$PortNumber) {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $PortNumber)
    try { $listener.Start() } catch { throw "El puerto 127.0.0.1:$PortNumber ya está en uso: elige otro con -Port" }
    finally { $listener.Stop() }
}

function Get-Percentile([double[]]$Values, [double]$P) {
    if (-not $Values.Count) { return $null }
    $sorted = $Values | Sort-Object
    return $sorted[[Math]::Min($sorted.Count - 1, [int][Math]::Floor($P * $sorted.Count))]
}

function Invoke-Run([string]$Image) {
    $run = '{0}-{1}' -f (Get-Date -Format 'yyyyMMddHHmmss'), [guid]::NewGuid().ToString('N').Substring(0, 8)
    $name = "nexaro-bench-$run"
    $volume = "nexaro-bench-$run"
    $base = "http://127.0.0.1:$Port"
    $origin = @{ Origin = $base }
    $email = 'bench@example.com'
    $password = [Convert]::ToBase64String((1..18 | ForEach-Object { [byte](Get-Random -Maximum 256) }))
    $turnsOut = @()
    try {
        if (Test-ContainerExists $name) { throw "Ya existe un contenedor ${name}: no se reutiliza" }
        if (Test-VolumeExists $volume) { throw "Ya existe un volumen ${volume}: no se reutiliza" }
        Assert-PortFree $Port
        Invoke-Docker @('volume', 'create', '--label', "nexaro.test=$run", $volume) | Out-Null
        $volumeRun = (Invoke-Docker @('volume', 'inspect', '-f', '{{ index .Labels "nexaro.test" }}', $volume))
        if ($volumeRun -ne $run) { throw "El volumen $volume no es de esta prueba" }
        Invoke-Docker @('run', '-d', '--name', $name, '--label', "nexaro.test=$run", '--network', $Network,
            '-p', "127.0.0.1:${Port}:8000", '--read-only', '--tmpfs', '/tmp:size=64m', '--cap-drop', 'ALL',
            '--security-opt', 'no-new-privileges', '--pids-limit', '200', '--memory', '1g', '--cpus', '2',
            '-v', "${volume}:/data", '-e', 'DATABASE_PATH=/data/nexaro.db', '-e', 'OLLAMA_BASE_URL=http://ollama:11434',
            '-e', "OLLAMA_MODEL=$Model", '-e', 'OLLAMA_NUM_CTX=4096', '-e', 'OLLAMA_KEEP_ALIVE=30m',
            '-e', "ALLOWED_ORIGINS=$base", '-e', 'API_DOCS=false', '-e', "AI_TIMEOUT_SECONDS=$TimeoutSeconds",
            '-e', "CHAT_HISTORY_MAX_CHARS=$HistoryChars", '-e', "OUTPUT_TOKENS_SHORT=$OutputTokens",
            '-e', "OUTPUT_TOKENS_DEFAULT=$OutputTokens", '-e', "OUTPUT_TOKENS_CODE=$OutputTokens",
            $Image) | Out-Null
        $healthy = $false
        for ($i = 0; $i -lt 60 -and -not $healthy; $i++) {
            $healthy = ((& docker inspect -f '{{.State.Health.Status}}' $name 2>$null | Out-String).Trim() -eq 'healthy')
            if (-not $healthy) { Start-Sleep -Seconds 2 }
        }
        if (-not $healthy) { throw "El contenedor $name no llegó a healthy" }

        $seedFile = Join-Path ([System.IO.Path]::GetTempPath()) "nexaro-bench-$run.py"
        [System.IO.File]::WriteAllText($seedFile, $seed)
        try { Invoke-Docker -Arguments @('exec', '-i', $name, 'python', '-', $email, $password) -StdinFile $seedFile | Out-Null }
        finally { Remove-Item -LiteralPath $seedFile -Force }

        $s = New-Object Microsoft.PowerShell.Commands.WebRequestSession
        $null = Invoke-RestMethod -Method Post "$base/api/auth/login" -WebSession $s -Headers $origin -ContentType 'application/json' `
            -Body (@{ email = $email; password = $password } | ConvertTo-Json)

        $conversation = $null
        for ($t = 0; $t -lt $Turns; $t++) {
            $body = @{ message = $questions[$t]; model = 'router' }
            if ($conversation) { $body.conversation_id = $conversation }
            $watch = [System.Diagnostics.Stopwatch]::StartNew()
            $reply = Invoke-RestMethod -Method Post "$base/api/chat" -WebSession $s -Headers $origin -ContentType 'application/json' `
                -TimeoutSec ($TimeoutSeconds + 30) -Body ($body | ConvertTo-Json)
            $watch.Stop()
            $conversation = $reply.conversation_id
            $turnsOut += [pscustomobject]@{ turno = $t + 1; total_s = [Math]::Round($watch.Elapsed.TotalSeconds, 1) }
            Write-Host ("  turno {0,2}: {1,6:N1} s  ({2})" -f ($t + 1), $watch.Elapsed.TotalSeconds, $reply.routing.model)
        }

        $usageFile = Join-Path ([System.IO.Path]::GetTempPath()) "nexaro-bench-usage-$run.py"
        [System.IO.File]::WriteAllText($usageFile, $usage)
        try { $rows = (Invoke-Docker -Arguments @('exec', '-i', $name, 'python', '-') -StdinFile $usageFile) | ConvertFrom-Json }
        finally { Remove-Item -LiteralPath $usageFile -Force }
        if (@($rows).Count -ne $Turns) { Write-Host "AVISO: $(@($rows).Count) registros de uso para $Turns turnos" -ForegroundColor Yellow }
        for ($t = 0; $t -lt [Math]::Min($Turns, @($rows).Count); $t++) {
            $r = $rows[$t]
            $turnsOut[$t] | Add-Member -NotePropertyMembers ([ordered]@{
                modelo = $r[0]; tokens_in = $r[2]; tokens_out = $r[3]
                carga_s = [Math]::Round(([double]$r[4]) / 1000, 1)
                primera_palabra_s = [Math]::Round((([double]$r[4]) + ([double]$r[5])) / 1000, 1)
                generacion_s = [Math]::Round(([double]$r[6]) / 1000, 1)
            })
        }
        return $turnsOut
    } finally {
        $containerRun = (& docker inspect -f '{{ index .Config.Labels "nexaro.test" }}' $name 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $containerRun -eq $run) {
            & docker rm -f $name *> $null
        }
        foreach ($v in (& docker volume ls -q --filter "label=nexaro.test=$run")) {
            if ($v -like 'nexaro-bench-*') { & docker volume rm $v *> $null }
        }
        $leftContainers = @(& docker ps -aq --filter "label=nexaro.test=$run")
        $leftVolumes = @(& docker volume ls -q --filter "label=nexaro.test=$run")
        if ($leftContainers.Count -or $leftVolumes.Count) {
            Write-Host "AVISO: quedan recursos de esta prueba (etiqueta nexaro.test=$run):" -ForegroundColor Yellow
            $leftContainers + $leftVolumes | ForEach-Object { Write-Host "  $_" }
        }
    }
}

Assert-Docker
$summary = @()
foreach ($image in $Images) {
    Write-Host ''
    Write-Host "==> $image ($Turns turnos, historial $HistoryChars caracteres, salida $OutputTokens tokens)"
    $result = Invoke-Run $image
    $safe = ($image -replace '[^A-Za-z0-9._-]', '_')
    $csv = Join-Path $env:TEMP "nexaro-bench-$safe.csv"
    $result | Export-Csv -LiteralPath $csv -NoTypeInformation -Encoding utf8
    $result | Format-Table -AutoSize | Out-String | Write-Host
    $steady = @($result | Where-Object { $_.turno -gt $WarmupTurns })
    $ttft = [double[]]@($steady | Where-Object { $null -ne $_.primera_palabra_s } | ForEach-Object { $_.primera_palabra_s })
    $total = [double[]]@($steady | ForEach-Object { $_.total_s })
    $models = @($result | Where-Object { $_.modelo } | ForEach-Object { $_.modelo })
    $switches = 0
    for ($i = 1; $i -lt $models.Count; $i++) { if ($models[$i] -ne $models[$i - 1]) { $switches++ } }
    $summary += [pscustomobject]@{
        imagen = $image
        'primera palabra p50 (s)' = Get-Percentile $ttft 0.5
        'primera palabra p95 (s)' = Get-Percentile $ttft 0.95
        'turno total p50 (s)' = Get-Percentile $total 0.5
        'cambios de modelo' = $switches
        csv = $csv
    }
}
Write-Host ''
Write-Host "RESUMEN (turnos posteriores al $WarmupTurns, cuando el historial ya está lleno):"
$summary | Format-Table -AutoSize | Out-String | Write-Host
