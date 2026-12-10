# ADR-0052: NEXARO Control Center y servicio `controller`

- **Estado:** Aceptada e implementada en `feat/control-center` (pendiente de revisión y fusión).
  El usuario eligió el contenedor `controller` el 2026-12-07.
- **Fecha:** 2026-12-07
- **Relacionado:** ADR-0051 (servicio `executor`), `docs/OPERATIONS.md`, `BACKUP_RESTORE.md`.

## Contexto (auditoría, fase 1)

**Administración que existía**, repartida en dos entradas del menú de usuario.

`#/admin` (`frontend/js/views/admin.js`) tiene cinco pestañas:

| Pestaña | Endpoints |
|---|---|
| Usuarios | `/api/admin/users*`, `/api/admin/settings/registration` |
| Auditoría | `/api/admin/audit` |
| Modelos | `/api/admin/models`, `/api/admin/models/registry`, `pull` y `delete` |
| Uso del modelo | `/api/admin/usage` |
| Operaciones | `/api/admin/status` |

`#/security` (`frontend/js/views/security.js`) usa `/api/admin/security`: un resumen derivado
de la auditoría.

Además, `#/models` muestra a los administradores el estado de las rutas del gateway
(`/api/admin/models`): el mismo dato que la pestaña «Modelos». Es un duplicado.

**Fuentes de datos reales que ya existen** (`apps/api/nexaro_api/system_status.py`):

- **Recursos:** CPU (carga y cuota del cgroup), memoria (cgroup y RSS) y disco (`statvfs`).
- **Ollama:** `/api/ps` y readiness.
- **Base de datos:** `quick_check`, versión del esquema y tamaño.
- **Backups:** el último, leído del JSON de estado.
- **Peticiones:** `RequestMetrics` en memoria (totales por clase, p50/p95 y últimos 5xx).
- **Generaciones:** generaciones en curso y uso de las últimas 24 h.

**Lo que no existía:**

| Funcionalidad | Situación previa |
|---|---|
| Historial de métricas | No había; todo se reiniciaba con el proceso |
| Alertas | No había |
| Logs consultables | Los logs iban solo a stdout (JSON, ya redactados por `observability/logs.py`) |
| Estado del `executor` en el panel | No aparecía |
| Decisiones del router consultables | Solo líneas de log |
| Control del ciclo de vida | No había |
| Historial de backups | No visible: los scripts PowerShell corren en Windows y el backend solo ve el último estado |

**Restricciones del sistema real:**

- **La UI depende del backend.** El backend sirve también el frontend; si se apaga, no hay
  interfaz.
- **Docker.** Arrancar y parar contenedores, sus estadísticas y sus logs exigen la API de
  Docker. Ni el backend ni el ejecutor deben tener acceso a ella.
- **Temperatura.** En Docker Desktop (WSL2) no hay `/sys/class/thermal`, así que se muestra
  «no disponible», sin inventar el dato.

## Opciones para el control del ciclo de vida

| | Opción | Problema |
|---|---|---|
| **A** | **Contenedor `controller` con el socket de Docker, allowlist y página de recuperación** | El socket equivale a root en la VM de Docker |
| B | Agente en Windows (tarea programada) | Solo sirve en Windows y se instala aparte |
| C | Sin control desde la interfaz | No cumple el punto I del encargo |

## Decisión: A

### Servicio `controller`

Va en compose, perfil `control`, con `restart: unless-stopped`.

**Imagen y entrada.** Usa la misma imagen que el backend, con
`python -m products.control_center.controller`. Solo usa la biblioteca estándar: habla con la
API de Docker por HTTP sobre el socket Unix.

**Acceso a Docker.**

- Es el único contenedor que monta `/var/run/docker.sock`.
- No monta `/data`, ni la configuración, ni los workspaces.

**Comunicación con el backend.**

- Socket Unix en el volumen `nexaro_controller`.
- `SO_PEERCRED`: solo acepta conexiones del uid del backend (10001), igual que el ejecutor.

**Lista cerrada de servicios** (`CONTROLLER_SERVICES`, por defecto: `ollama`,
`nexaro-executor`, `nexaro-backend`, en el orden de arranque). Acepta solo estas operaciones:

- `status`, `stats` y `logs`: solo lectura;
- `start`, `stop`, `restart`, `recover`, `shutdown`, `startup`.

Nunca acepta comandos, imágenes, montajes ni nombres que no estén en la lista. El controller no
puede pararse a sí mismo.

**Cada operación:**

1. Toma un único cerrojo; si está ocupado, responde 409.
2. Se ejecuta con un timeout.
3. Comprueba el resultado real: el estado del contenedor y su healthcheck.
4. Informa de los fallos parciales servicio a servicio.
5. Queda registrada en el diario propio del controller (JSONL en su volumen), que sobrevive a
   la caída del backend. Además, el backend la registra en su auditoría, con el usuario que la
   pidió.

**Página de recuperación.**

- Está en `127.0.0.1:${CONTROLLER_PORT:-8003}`.
- Solo permite ver el estado y **arrancar** la plataforma: nada destructivo.
- Exige un token local (`docker exec nexaro-controller cat /state/token`) y valida `Origin`.

Así, apagar la plataforma desde el Control Center no impide volver a arrancarla.

### Control Center (backend)

**Ruta.** `#/control`: una sola entrada de menú para administradores, que sustituye a `#/admin`
y `#/security`. Las rutas antiguas redirigen a la nueva.

**Módulos:** Overview, Infraestructura, IA y modelos, Agentes, Rendimiento, Logs, Backups,
Seguridad y Sistema.

**Servicios.** Los del backend viven en `apps/api/nexaro_api/control/` (el router es
`routers/control.py`) y el controller en `products/control_center/`; nada se concentra en
`admin.py`:

| Servicio | Qué hace |
|---|---|
| `metrics.py` + `monitor.py` | Muestreo periódico (`CONTROL_SAMPLE_SECONDS`, 60 s por defecto) en la tabla `metric_samples`. Retención de `CONTROL_RETENTION_DAYS` días |
| `alerts.py` | Reglas sobre métricas reales. Umbrales editables en `control_thresholds`. Una sola alerta abierta por regla y objetivo (deduplicación). Se resuelve sola al desaparecer la condición. Reconocible y con historial |
| `services.py` | Inventario y estado: backend, frontend, base de datos, Ollama, ejecutor y controller, más los contenedores que informa el controller. Guarda los cambios de estado en `service_events` |
| `logbuffer.py` | Búfer en memoria de los logs del backend, ya redactados, más los logs de contenedores vía controller, redactados otra vez. Filtros por servicio, nivel, texto, intervalo e id de petición. Exportación auditada |

### Alcance que queda fuera de esta decisión

- **Detener ejecuciones de agentes:** el ejecutor procesa una cada vez y no tiene cancelación
  segura. Se muestra como «no soportado», sin simularlo.
- **Restaurar desde la interfaz:** descartado en esta versión (fase 7). Restaurar sustituye la
  base de datos y los workspaces de la instalación real; es una decisión que afecta a datos y,
  por las reglas del proyecto, la toma el propietario (NEEDS_HUMAN). Mientras tanto, el Control
  Center verifica las copias y muestra el procedimiento con `restore_nexaro.ps1`, que ya hace las
  comprobaciones previas, la copia «pre-restore» y la confirmación escrita.

## Consecuencias

- **Riesgo principal.** Si el controller se ve comprometido, el atacante tiene la API de Docker.
  Mitigaciones:
  - sin puertos salvo el de loopback;
  - sin datos montados;
  - la API que expone al backend es cerrada (no admite operaciones ni nombres arbitrarios);
  - `cap_drop: ALL` y `no-new-privileges`;
  - raíz de solo lectura.
- **Se añade la migración 24** (métricas, alertas, umbrales y eventos de servicio).
- **Opcional.** Sin el perfil `control`, el Control Center funciona igual, pero las
  operaciones de ciclo de vida y los logs de contenedores aparecen como «controller no
  disponible».

## Verificación con Docker real (fase 6)

Con Docker Engine en Linux, el servicio `controller` de `compose.yaml` (imagen de prueba con el
mismo código) gestionó contenedores reales: parada y arranque en orden, cerrojo (409), uid ajeno
rechazado, servicio fuera de la lista rechazado, logs con secretos redactados, página de
recuperación (Origin, token, límite de intentos) y diario. La prueba encontró dos fallos, ya
corregidos y con test:

- un contenedor `unhealthy` agotaba el plazo entero antes de informar: ahora falla en el acto;
- un proceso que muere al arrancar se daba por arrancado: sin healthcheck se exige seguir en
  marcha `CONTROLLER_SETTLE_SECONDS` y, sin política de reinicio, el fallo es inmediato.
