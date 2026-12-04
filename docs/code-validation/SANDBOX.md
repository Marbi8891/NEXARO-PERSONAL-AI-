# Sandbox de ejecución de código (ADR-0041, Fase 3)

## Arquitectura

```text
backend (sin socket)
  └─ HTTP + token → nexaro-runner (sin socket)
                       └─ HTTP + token → docker-broker
                                           └─ /var/run/docker.sock
                                               └─ contenedor efímero aislado
```

| Componente | Responsabilidad | Límite |
|---|---|---|
| `packages/code_validation/sandbox.py` | Cliente del runner; traduce resultados a `ExecutionResult` | El backend nunca ejecuta código ni accede a Docker |
| `apps/runner/nexaro_runner/main.py` | API interna `/health` y `POST /run`; valida archivos y plazos | Sin socket, sin puertos publicados, token obligatorio |
| `apps/runner/nexaro_runner/docker_api.py` | Construye la especificación fija y gestiona el ciclo del contenedor | Solo envía opciones; no concede permisos al código |
| `apps/runner/nexaro_runner/docker_broker.py` | API Docker limitada y autenticada; valida cada operación y la especificación completa de creación | Único servicio que monta el socket; rechaza rutas ajenas a contenedores, imágenes, comandos, privilegios, montajes, dispositivos y redes distintas de `none` |
| `infrastructure/sandbox` | Imagen Python + pytest + Ruff, sin pip | Usuario 65534, raíz de solo lectura y sin red |

El broker no es un proxy HTTP genérico. Solo permite listar contenedores con la etiqueta `nexaro.sandbox=1`, crear contenedores con nombre y etiqueta esperados, iniciar, esperar, inspeccionar, leer logs, matar y borrar contenedores con esa etiqueta. Antes de operar sobre un ID vuelve a inspeccionarlo y verifica la etiqueta.

La creación exige coincidencia exacta de los campos superiores y de `HostConfig`: imagen configurada, comando fijo, uid 65534, red desactivada, raíz de solo lectura, sin privilegios, capacidades, binds, mounts ni dispositivos, y límites de memoria, CPU, procesos, tmpfs y ulimits. El entorno del contenedor solo admite las seis variables definidas por el runner. El broker rechaza campos adicionales. El cuerpo HTTP se limita a 180 KB y se lee por streaming; el payload base64 se limita a 120 KB y debe decodificar a 1–50 archivos UTF-8 con rutas POSIX normalizadas, sin traversal, duplicados ni NUL. También se rechazan parámetros de consulta duplicados.

El runner y el broker comparten un token interno. El renderer, los agentes y el backend no reciben el socket ni el token del broker. El broker corre como root para acceder al socket, con capacidades eliminadas, `no-new-privileges`, filesystem de solo lectura y red interna dedicada. El montaje `:ro` del socket no convierte la API Docker en solo lectura; la restricción real está en el broker.

## Aislamiento de cada ejecución

Cada ejecución usa un contenedor nuevo: `--network none`, uid 65534, raíz de solo lectura, sin capacidades, `no-new-privileges`, memoria sin swap (512 MB por defecto), 1 CPU, 64 procesos, `/tmp` tmpfs `noexec,nosuid,nodev` de 64 MB, límite de escritura, timeout y logs limitados. Se elimina el contenedor en un `finally`; los huérfanos se detectan al arrancar el runner.

Los límites de memoria, CPU, procesos e imagen se comparten como configuración de operador entre runner y broker. Si difieren, el broker rechaza la creación. No hay instalación de dependencias ni salida de red en v1.

## Activación (Windows / PowerShell 7)

El override sigue siendo opcional. Sin él, el stack normal no contiene runner, broker ni socket y la validación que requiera ejecución debe informar `NOT_EXECUTED`.

```powershell
docker build -t nexaro-sandbox-python:1 infrastructure/sandbox
# Genera un token de al menos 32 caracteres y guárdalo en .env como NEXARO_RUNNER_TOKEN.
-join ((48..57)+(97..122) | Get-Random -Count 48 | ForEach-Object {[char]$_})
docker compose -f compose.yaml -f compose.sandbox.yaml config
docker compose -f compose.yaml -f compose.sandbox.yaml up -d --build
docker compose -f compose.yaml -f compose.sandbox.yaml ps
```

## Verificación pendiente del broker

El broker es una sustitución de seguridad del antiguo Docker Socket Proxy. Se han añadido pruebas unitarias para:

- rechazo de privilegios, red host, binds y capacidades adicionales;
- rechazo de imágenes y comandos diferentes;
- rechazo de traversal, rutas no normalizadas, rutas duplicadas y payloads inválidos;
- límite del cuerpo por streaming y rechazo de parámetros duplicados;
- autenticación obligatoria;
- rechazo de rutas Docker no permitidas;
- verificación de la etiqueta antes de operar sobre un contenedor;
- topología Compose: solo el broker monta el socket y el backend no puede alcanzar la red del broker.

Estas pruebas todavía deben ejecutarse en CI y en Docker Desktop para Windows. Hasta que pasen, no habilites el runner para agentes autónomos ni consideres cerrada esta fase. La ejecución de validación solo debe habilitarse manualmente en un entorno de desarrollo controlado.

## Riesgos que siguen existiendo

- El broker es un componente de alta confianza. Una vulnerabilidad de ejecución remota en el propio broker aún podría comprometer el host porque posee acceso al socket Docker. Debe mantenerse pequeño y con una superficie de red mínima.
- Docker Desktop para Windows y Enhanced Container Isolation deben probarse en el equipo de destino. El acceso al socket puede comportarse de forma distinta según la configuración de Desktop.
- El resultado de pytest lo produce el código evaluado. Un proyecto hostil podría manipular sus propios tests o su informe; el sandbox reduce el riesgo para el anfitrión, pero no convierte el resultado en una prueba independiente de corrección.
- El contenedor no tiene red ni dependencias externas. Solo se admiten las bibliotecas incluidas en la imagen.
- El límite de payload codificado es 120 KB por ejecución.
- `scripts/quality_eval.py` conserva su sandbox CLI independiente porque tiene un uso distinto (evaluación de modelos).

## Historial de pruebas anterior

La versión anterior del runner y del proxy se probó en un entorno Docker Linux con el conjunto de pruebas de aislamiento descrito en la auditoría de 2026-11-30. Esos resultados no validan el nuevo broker. No se deben usar como evidencia de que el broker actual funciona en Docker Desktop.
