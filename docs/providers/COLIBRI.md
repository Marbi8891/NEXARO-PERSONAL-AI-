# Proveedor Colibrì

Colibrì es un motor de inferencia local (C, Apache-2.0) que ejecuta modelos grandes de tipo MoE
leyendo los expertos desde disco. Su servidor, `coli serve`, habla una API compatible con OpenAI.
En NEXARO es un proveedor más del AI Gateway (ADR-0061): mismas políticas, cortacircuitos,
respaldo y registro de uso que Ollama. **Está desactivado por defecto** y NEXARO arranca sin él.

## Estado de verificación

| Qué | Estado |
|---|---|
| Cliente (`ColibriProvider`), errores, streaming, cancelación | Implementado. Probado con HTTP simulado |
| Gateway, cortacircuitos, respaldo Ollama↔Colibrì, modelo fijado, uso, router, API de chat | Probado con HTTP simulado |
| Contrato HTTP con el servidor real de Colibrì 2.4.0 (`c/openai_server.py`) | Probado con **motor falso** (sin pesos): rutas, SSE, errores, clave, cancelación |
| Inferencia real con un modelo | **Sin probar** (no había hardware ni pesos). Prueba lista: ver «Comprobar» |
| Tool calling, imágenes, `reasoning_content` | No se usan: NEXARO solo envía texto |

## 1. Instalar Colibrì

Sigue la guía oficial (<https://github.com/JustVugg/colibri>): `./start-here.sh` (o
`START-HERE.bat` en Windows) detecta el hardware, recomienda un modelo y lo descarga. La descarga,
actualización o borrado de modelos la haces tú con las herramientas de Colibrì; NEXARO **no**
descarga ni borra modelos de Colibrì.

## 2. Arrancar el servidor

```bash
cd colibri/c
COLI_MODEL=/ruta/al/modelo ./coli serve --host 127.0.0.1 --port 8000 --model-id glm-5.2-colibri
```

- Puerto por defecto: **8000**. Un proceso sirve **un** modelo (`--model-id`).
- Con NEXARO en Docker añade `--allowed-host host.docker.internal`: la guarda anti DNS-rebinding de
  Colibrì rechaza (403) cualquier `Host` que no sea loopback o esté en esa lista.
- Opcional: `COLI_API_KEY=<clave>` para exigir `Authorization: Bearer`.
- Los modelos grandes pueden tardar minutos en leer el prompt la primera vez: sube
  `AI_TIMEOUT_SECONDS` (p. ej. 600).

## 3. Conectarlo con NEXARO

### Sin Docker (`.env`)

```dotenv
COLIBRI_ENABLED=true
COLIBRI_BASE_URL=http://127.0.0.1:8000
COLIBRI_MODEL=glm-5.2-colibri          # el --model-id de coli serve
# COLIBRI_API_KEY=                     # solo si el servidor usa COLI_API_KEY
AI_PROVIDER_ORDER=ollama,colibri       # Colibrì como respaldo de Ollama
# AI_PROVIDER_ORDER=colibri,ollama     # Colibrì como principal (lo usan el selector y el router)
```

Las dos condiciones son obligatorias: con `colibri` en el orden y `COLIBRI_ENABLED=false`, la
aplicación no arranca (mensaje claro); con `COLIBRI_ENABLED=true` y sin `colibri` en el orden, no
cambia nada.

`COLIBRI_BASE_URL` solo admite destinos locales: loopback, IP privada (10/8, 172.16/12,
192.168/16), enlace local, 100.64/10 (Tailscale), `localhost`, un nombre de un solo nivel
(servicio de Compose) o terminado en `.internal`, `.local` o `.home.arpa`. Una URL pública hace
que la aplicación no arranque: un proveedor local no puede convertirse en una salida de datos
fuera de la política de nube. La comprobación es sobre el texto de la URL, no sobre el DNS.

### Con Docker Compose

`compose.yaml` no pasa `AI_PROVIDER_ORDER` al contenedor (así un `.env` copiado no puede activar la
nube). Para Colibrì hay un archivo aparte:

```bash
# .env
COLIBRI_MODEL=glm-5.2-colibri
# COLIBRI_PROVIDER_ORDER=ollama,colibri   # por defecto; o colibri,ollama
# COLIBRI_BASE_URL=http://host.docker.internal:8000
# COLIBRI_API_KEY=

docker compose -f compose.yaml -f compose.colibri.yaml up -d
```

Colibrì corre en el anfitrión, no en Compose. Docker Desktop (Windows/macOS) resuelve
`host.docker.internal`; en Linux lo añade `compose.colibri.yaml` (`host-gateway`), y además
`coli serve` debe escuchar en una dirección alcanzable desde el contenedor (no solo 127.0.0.1).

## 4. Seleccionar modelos

- **Colibrì principal** (`colibri,ollama`): el selector de modelo y «Según la tarea» (router) ven el
  modelo que sirve Colibrì. Un modelo fijado por el usuario nunca se sustituye: si Colibrì no lo
  sirve, el chat responde «modelo no disponible».
- **Colibrì secundario** (`ollama,colibri`): solo responde cuando Ollama falla antes de empezar
  (respaldo de la cadena configurada). El selector y el router siguen usando los modelos de Ollama.
- El router no le supone especialidades (no hay ficha declarada); usa lo medido: contexto que
  informa Colibrì, disponibilidad y velocidad observada.

## 5. Comprobar la disponibilidad

```bash
curl http://127.0.0.1:8000/health          # {"status":"ok"} con el motor vivo
curl http://127.0.0.1:8000/v1/models       # el modelo servido (y su context_length)
```

En NEXARO: **Administración → Modelos** muestra la ruta `colibri`, su salud y el estado del
cortacircuitos. Pruebas opcionales:

```bash
# Contrato con el código del servidor de Colibrì (sin pesos):
COLIBRI_SOURCE_DIR=/ruta/a/colibri/c pytest -m colibri tests/integration/test_colibri_live.py
# Servidor real con modelo (una respuesta corta):
COLIBRI_TEST_BASE_URL=http://127.0.0.1:8000 COLIBRI_TEST_MODEL=glm-5.2-colibri \
  pytest -m colibri tests/integration/test_colibri_live.py
```

## 6. Desactivar y volver al funcionamiento anterior

1. `.env`: `COLIBRI_ENABLED=false` y `AI_PROVIDER_ORDER=ollama` (o quita las líneas).
2. Docker: `docker compose -f compose.yaml up -d` (sin `compose.colibri.yaml`).
3. Reinicia el backend. No hay migraciones ni datos que deshacer; el historial de uso de Colibrì
   queda en `model_usage` con `provider = 'colibri'`.

## Diferencias con Ollama que conviene saber

| Tema | Colibrì |
|---|---|
| Concurrencia | Una generación por ranura KV; el resto espera en cola (por defecto 8, 300 s). Cola llena → 429 → NEXARO lo trata como indisponible (reintento y cortacircuitos) |
| Último mensaje `assistant` | Colibrì **continúa** ese turno (Ollama responde uno nuevo). NEXARO no envía conversaciones que terminen así |
| Razonamiento | Llega aparte (`reasoning_content`) y NEXARO no lo muestra |
| Métricas | Tokens y `finish_reason` de Colibrì; TTFT y tiempo de generación medidos por NEXARO; sin carga ni tiempos internos |
| Gestión de modelos | Fuera de NEXARO (instalador de Colibrì) |
