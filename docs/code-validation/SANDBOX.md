# Sandbox de ejecución de código (ADR-0041, Fase 3)

## Arquitectura

backend --HTTP + token--> nexaro-runner --HTTP + token--> Docker API broker --socket--> Docker
  runner_net                    runner_net + docker_api        docker_api

| Componente | Responsabilidad |
|---|---|
| packages/code_validation/sandbox.py | Cliente del backend; no ejecuta código ni accede a Docker |
| apps/runner/nexaro_runner | Valida archivos y construye una especificación fija para cada ejecución |
| apps/docker_broker/nexaro_docker_broker | Único servicio conectado al socket; valida la creación y limita las operaciones de ciclo de vida |
| infrastructure/sandbox | Imagen Python con pytest y Ruff; sin pip en tiempo de ejecución |

El broker no es un proxy HTTP genérico. Solo expone ping, listado filtrado, creación validada,
inicio, espera, kill, inspección, logs y borrado de contenedores del sandbox. Rechaza rutas como
exec, imágenes, redes, volúmenes y operaciones de host. La creación exige una lista exacta de
campos, imagen fijada, usuario 65534, red deshabilitada, raíz de solo lectura, capacidades
eliminadas, sin montajes ni dispositivos, y los límites configurados de memoria, CPU y procesos.
El runner y el broker autentican las peticiones con NEXARO_RUNNER_TOKEN.

El broker comprueba la configuración de los contenedores etiquetados antes de adoptarlos tras un
reinicio. Esto evita que una etiqueta por sí sola convierta cualquier contenedor del host en un
contenedor gestionado. El runner no tiene acceso al socket y el broker no comparte la red del
backend.

Límite de confianza: el broker sigue teniendo acceso efectivo a la API de Docker, que equivale a
un acceso de alto privilegio sobre el host. Montar el socket con :ro no convierte la API en solo
lectura. La defensa depende de que el broker y su allowlist no puedan ser eludidos. Una
vulnerabilidad en el propio broker o en Docker podría comprometer el anfitrión. Para cargas de
agentes no confiables, sigue siendo preferible un daemon rootless o una VM dedicada, si el entorno
lo permite.

Cada ejecución usa un contenedor nuevo: red deshabilitada, raíz de solo lectura, uid 65534, sin
capacidades, no-new-privileges, memoria sin swap, CPU y procesos limitados, /tmp tmpfs noexec,
límites de archivos y timeout. Se borra al terminar; los huérfanos se revisan al arrancar.

## Activación (Windows / PowerShell 7)

Construye la imagen sandbox con:
docker build -t nexaro-sandbox-python:1 infrastructure/sandbox

Define dos secretos distintos, NEXARO_RUNNER_TOKEN y NEXARO_DOCKER_BROKER_TOKEN, ambos con al menos 32 caracteres aleatorios, en .env. Después valida y levanta:
docker compose -f compose.yaml -f compose.sandbox.yaml config
docker compose -f compose.yaml -f compose.sandbox.yaml up -d --build
docker compose -f compose.yaml -f compose.sandbox.yaml ps

El override es opcional. Sin él no se publica el runner ni se monta el socket Docker y la validación
de código que requiera ejecución debe indicar NOT_EXECUTED.

## Pruebas y estado de verificación

Se han añadido pruebas unitarias del broker para rechazar Privileged, montajes, rutas de exec y
peticiones sin token. También se revalida la configuración al recuperar contenedores tras un
reinicio. La CI de la PR debe confirmar Ruff, mypy, pruebas y cobertura.

Pendiente de verificación real: Docker Desktop en Windows, compatibilidad del socket, arranque
del broker, ciclo completo runner → broker → Docker, limpieza de contenedores y pruebas de escape.
No se debe activar la ejecución de agentes autónomos hasta completar esas comprobaciones. El
resultado de pytest procede del propio código evaluado y no debe tratarse como una prueba frente a
un atacante que intente falsificar deliberadamente el resultado.
