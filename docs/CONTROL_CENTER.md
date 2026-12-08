# NEXARO Control Center

Guía de administración del Control Center (`#/control`): qué muestra cada sección, de dónde sale
cada dato, quién puede hacer qué, cómo se activa el control de los servicios y cómo se apaga y se
vuelve a arrancar la plataforma. La decisión de diseño está en
[ADR-0052](decisions/0052-control-center.md).

## 1. Qué es

Una sola vista para administradores con navegación interna. Sustituye a las antiguas
«Administración» (`#/admin`) y «Seguridad» (`#/security`): esas rutas redirigen aquí, a Usuarios y
a Seguridad. En el menú de usuario hay una única entrada, «Control Center».

| Grupo | Sección | Ruta | Qué hay | Se refresca solo |
|---|---|---|---|---|
| Estado | Resumen | `#/control` | Estado global, servicios, recursos, API, IA, alertas activas y últimas operaciones | Sí |
| | Alertas | `#/control/alertas` | Alertas activas e historial; reconocer | Sí |
| | Infraestructura | `#/control/infraestructura` | Servicios con dependencias, último fallo e historial de cambios; contenedores (CPU y memoria de Docker); panel de operaciones | Sí |
| | Rendimiento | `#/control/rendimiento` | Series de 1 h, 6 h, 24 h o 7 días con umbrales; edición de umbrales | Sí |
| | Logs | `#/control/logs` | Registros del backend y de los contenedores, con filtros, correlación por petición y exportación | No (formulario) |
| Plataforma | IA y modelos | `#/control/ia` | Estado (rutas, modelos en memoria, inferencia, fallos, decisiones del router), instalar y desinstalar modelos, uso y coste | No |
| | Agentes | `#/control/agentes` | Ejecución de herramientas, ejecutor, aprobaciones, ejecuciones | Sí |
| | Backups | `#/control/backups` | Última copia, historial y verificación de integridad, procedimiento de restauración | No |
| | Sistema | `#/control/sistema` | Arrancar, parar, reiniciar y recuperar servicios; apagar y arrancar NEXARO; diario del controller | Sí |
| | Red privada | `#/control/red` | Tailscale: estado, Serve, dispositivos, servicios, diagnóstico, seguridad y plan de activación (solo lectura, [REMOTE_ACCESS.md](../REMOTE_ACCESS.md)) | Sí |
| Gobierno | Seguridad | `#/control/seguridad` | Controles, administradores, sesiones activas y resumen de la auditoría | No |
| | Usuarios | `#/control/usuarios` | Altas, aprobaciones, activación y registro público | No |
| | Auditoría | `#/control/auditoria` | Eventos de auditoría con filtro | No |

La actualización automática (15 s, 30 s o 1 min) se guarda en el navegador. No repinta con la
pestaña oculta, con un diálogo abierto ni mientras se escribe en un campo del panel.

## 2. De dónde sale cada dato

Nada se estima: lo que el sistema no da se muestra como «—» o «No disponible».

| Dato | Origen |
|---|---|
| CPU del backend | `cpu.stat` del cgroup del contenedor (`usage_usec`), diferencia entre dos muestras. Fuera de un contenedor con cgroup v2 no hay dato |
| Memoria | cgroup del contenedor (uso y límite) o, si no hay cgroup, RSS del proceso |
| Disco | `statvfs` del volumen de datos |
| Temperatura | **No disponible.** Docker Desktop (WSL2) no expone sensores al contenedor |
| Latencia, peticiones, 5xx | Métricas de peticiones del backend, en memoria (se reinician con el proceso) |
| Series históricas | Tabla `metric_samples`, una muestra cada `CONTROL_SAMPLE_SECONDS`, `CONTROL_RETENTION_DAYS` días |
| Estado de servicios | Comprobación real en cada consulta: backend, frontend (`index.html`), base de datos (`quick_check`), Ollama (readiness), ejecutor (socket y atestación), controller, y los contenedores que informa el controller |
| Historial de servicios | Tabla `service_events`: solo los cambios de estado, al muestrear |
| CPU y memoria por contenedor | API de Docker (`stats`), a través del controller |
| Decisiones del router | Las 50 últimas en memoria, sin texto de los mensajes |
| Ejecuciones de herramientas | Auditoría (`agent_execution.run`) |
| Historial de copias | Carpeta de copias montada en solo lectura en el controller (`manifest.json` y `SHA256SUMS`) |

En Docker Desktop para Windows, la CPU y la memoria del sistema son las de la máquina virtual de
WSL2, no las de Windows.

## 3. Alertas

Tres niveles: INFO, WARNING y CRITICAL.

- **Deduplicación.** Una sola alerta activa por regla y objetivo (índice único en la base). Si la
  condición persiste, sube el contador y la fecha de la última vez.
- **Escalado.** Si pasa de WARNING a CRITICAL, la alerta se reabre aunque estuviera reconocida.
- **Resolución.** Automática cuando el valor baja un 10 % por debajo del umbral (histéresis, para
  no oscilar). Reconocer no cierra la alerta.
- **Historial.** Las resueltas se conservan.

| Regla | Aviso | Crítico |
|---|---|---|
| CPU del backend | 80 % | 95 % |
| Memoria del backend | 85 % | 95 % |
| Disco de datos | 85 % | 95 % |
| Latencia API p95 | 2000 ms | 5000 ms |
| Errores 5xx (con al menos 20 peticiones en el intervalo) | 2 % | 10 % |
| Fallos de inferencia en 15 min | 3 | 10 |
| Servicio caído o degradado | degradado | caído |
| Copia de seguridad (sin ninguna copia: INFO) | antigua (> 26 h) | fallida |

Los umbrales numéricos se cambian en Rendimiento. El servidor exige aviso ≤ crítico y lo registra
en la auditoría (`control.threshold.update`).

## 4. Logs

- **Backend.** Búfer en memoria (`CONTROL_LOG_BUFFER` entradas) del logger `nexaro`. Se vacía al
  reiniciar el backend; el registro completo sigue en `docker logs nexaro-backend`.
- **Contenedores.** A través del controller (`docker logs` con `tail`). El nivel se deduce de la
  línea (`level=error`, `ERROR`, `Traceback`); si no se reconoce, stderr cuenta como WARNING.
- **Filtros.** Origen, nivel mínimo, texto (también en los campos: ruta, estado, método), ID de
  petición, desde y máximo.
- **Correlación.** Pulsar el ID de una petición muestra todos sus registros. El mismo ID va en la
  cabecera `X-Request-ID` de cada respuesta.
- **Redacción.** Antes de guardar y antes de mostrar se ocultan claves con nombre sensible y, dentro
  del texto, `Bearer ...`, claves `nxr_` y `sk-`, y `password=`, `token=` y similares.
- **Exportación.** JSON con los filtros aplicados, ya redactado; queda en la auditoría
  (`control.logs.export`).

## 5. Modelo de permisos

| Capa | Control |
|---|---|
| Interfaz | La ruta `#/control` y la entrada del menú solo existen para administradores. **No es una medida de seguridad**: es comodidad |
| API `/api/control/*` | Sesión y rol `admin` comprobados en el servidor en cada petición. Límite por administrador (`CONTROL_REQUESTS_PER_MINUTE`, 429) |
| Escrituras | `Origin` permitido. Auditoría de umbrales, reconocimientos, exportaciones, verificaciones y acciones de sistema |
| Acciones destructivas (parar, reiniciar, apagar) | Además, escribir `CONFIRMAR`: el servidor lo comprueba, no basta con un clic |
| Backend → controller | Socket Unix en un volumen propio; el controller solo acepta el uid del backend (`SO_PEERCRED`) |
| Controller → Docker | Lista cerrada de contenedores (`CONTROLLER_SERVICES`); operaciones tipadas; nunca comandos, imágenes, montajes ni nombres arbitrarios; nunca se para a sí mismo |
| Página de recuperación | Solo `127.0.0.1`; token local; `Origin` local; 5 intentos por minuto; solo puede **arrancar** |

Ni el frontend ni el backend ni el ejecutor tienen acceso al socket de Docker: solo el controller.

## 6. Activar el control de los servicios (perfil `control`)

Sin el perfil, el Control Center funciona igual, salvo Sistema, los logs de contenedores, el
historial de copias y las estadísticas por contenedor, que dicen «controller no activado».

En `.env` (no se versiona):

```dotenv
CONTROLLER_SOCKET=/run/nexaro-controller/controller.sock
# Opcionales
CONTROLLER_PORT=8003
CONTROLLER_SERVICES=ollama,nexaro-executor,nexaro-backend
CONTROLLER_ACTION_TIMEOUT=180
NEXARO_BACKUP_ROOT=C:\Users\<usuario>\NEXARO-Backups
```

`CONTROLLER_SERVICES` va en orden de arranque; la parada es en orden inverso. Pon solo los
contenedores que existen en tu instalación: si uno no existe, su acción falla con «no existe el
contenedor».

Desde la carpeta del repositorio, en PowerShell 7:

```powershell
docker compose --profile agents --profile control up -d --build
docker compose ps
docker exec nexaro-controller cat /state/token
```

Resultado esperado: `nexaro-controller` aparece `healthy`, el puerto `127.0.0.1:8003` publicado y
el último comando imprime el token de la página de recuperación. Guárdalo en tu gestor de
contraseñas.

**Riesgo asumido (ADR-0052).** Quien controle el contenedor `controller` controla Docker. Por eso
no tiene datos montados, no expone más que la página local, tiene la raíz de solo lectura, sin
capacidades y con `no-new-privileges`, y su API hacia el backend es cerrada.

## 7. Apagar y arrancar desde el Control Center

**Apagar NEXARO** (Sistema → «Apagar NEXARO», escribir `CONFIRMAR`):

1. El backend registra la petición en la auditoría.
2. El controller para los servicios en orden inverso (backend, ejecutor, Ollama) y comprueba que
   cada uno se ha detenido de verdad.
3. La interfaz deja de responder porque el backend está parado. Es lo esperado.
4. El controller sigue en marcha y el resultado queda en su diario.

**Arrancar de nuevo** con el backend apagado:

1. Abre `http://127.0.0.1:8003` en el mismo equipo.
2. Pega el token y pulsa «Arrancar NEXARO».
3. El controller arranca en orden (Ollama, ejecutor, backend) y espera a que cada uno esté en
   marcha y sano. Si uno falla, no arranca los que dependen de él y lo dice.

Si tampoco responde el controller:

```powershell
docker compose --profile agents --profile control up -d
```

**Resultados de una acción.** Se informa servicio a servicio:

| Resultado | Significado |
|---|---|
| Completado y verificado | Estado real alcanzado (y sano, si tiene healthcheck) |
| No llegó a tiempo | `CONTROLLER_ACTION_TIMEOUT` superado |
| Se detuvo al arrancar | El proceso murió al arrancar (sin política de reinicio, se detecta en el acto) |
| En marcha pero no sano | El healthcheck agotó sus reintentos |
| Omitido | Falló una dependencia anterior en la cadena |
| Parcial | Unos servicios lo lograron y otros no |

Sin healthcheck, un servicio debe seguir en marcha `CONTROLLER_SETTLE_SECONDS` (3 s) para contar
como arrancado. Solo hay una operación a la vez; otra petición recibe 409 («ya hay otra operación
en curso»).

Parar o reiniciar el backend corta la propia petición: la interfaz lo dice y vuelve a responder
cuando el backend arranca.

## 8. Copias de seguridad desde el Control Center

- **Última copia:** el estado que escribe `backup_nexaro.ps1`.
- **Historial y verificación:** con el controller activo, cada copia se puede verificar (sumas
  SHA-256 de `SHA256SUMS`, lo mismo que el paso 1 de `verify_backup.ps1`). Queda en la auditoría.
- **Restaurar no se hace desde el navegador.** Restaurar sustituye la base de datos y los
  workspaces y exige el backend parado: se hace con `scripts/restore_nexaro.ps1`, que verifica la
  copia, hace una copia previa y no borra nada (ver [BACKUP_RESTORE.md](../BACKUP_RESTORE.md)).
  La sección Backups muestra el procedimiento.

## 9. API

Todas bajo `/api/control`, solo administradores. Errores con el formato común
(`{"detail": ...}`).

| Método | Ruta | Notas |
|---|---|---|
| GET | `/overview` | Estado global, servicios, recursos, API, IA, alertas activas, últimas operaciones administrativas y estado del monitor |
| GET | `/services` | Servicios con `status` (`ok`, `degraded`, `down`, `disabled`, `unknown`), detalle, tiempo de respuesta, dependencias y último fallo |
| GET | `/services/{name}/events?limit=50` | Cambios de estado |
| GET | `/metrics?range=1h\|6h\|24h\|7d` | Serie (máx. 300 puntos), umbrales e intervalo. `requests_per_min` y `error_rate_5xx` se calculan entre muestras |
| GET | `/thresholds` | Umbrales vigentes y por defecto |
| PUT | `/thresholds/{key}` | `{"warning", "critical"}`; 422 si aviso > crítico. Origin y auditoría |
| GET | `/alerts?status=active\|open\|acknowledged\|resolved\|all` | |
| POST | `/alerts/{id}/acknowledge` | Origin y auditoría |
| GET | `/logs` | `source` (`backend` o `container:<nombre>`), `level`, `q` (≤ 200), `request_id`, `since`, `until` (ISO 8601), `limit` (≤ 1000) |
| GET | `/logs/export` | Mismos filtros; descarga JSON; auditado |
| GET | `/ai` | Modelo, router, rutas, modelos en memoria, inferencia y fallos de 24 h, decisiones recientes |
| GET | `/agents` | Agentes, ejecución y ejecutor, aprobaciones, ejecuciones; `can_cancel_runs: false` |
| GET | `/backups` | Última copia e historial (con controller) |
| POST | `/backups/{name}/verify` | Sumas SHA-256; 404 si no existe; Origin y auditoría |
| GET | `/security?days=14` | Resumen de auditoría, administradores, sesiones activas y controles |
| GET | `/system` | Estado del controller, servicios gestionados y diario |
| GET | `/system/stats` | CPU y memoria por contenedor; 503 sin controller |
| GET | `/network` | Red privada (ADR-0053): estado del agente, resumen, dispositivos, servicios, diagnósticos, operaciones y alertas. Solo lectura |
| GET | `/network/plan` | Pasos de activación con el puerto real, marcando los hechos. No ejecuta nada |
| POST | `/system/actions` | `{"action": start\|stop\|restart\|recover\|shutdown\|startup, "service"?, "confirm"?}`. Parar, reiniciar y apagar exigen `confirm: "CONFIRMAR"` (422). 409 si hay otra en curso; 503 sin controller. Se audita antes (`control.system.request`) y después (`control.system.action`) |

## 10. Variables de entorno

| Variable | Por defecto | Para qué |
|---|---|---|
| `CONTROL_SAMPLE_SECONDS` | `60` | Intervalo de muestreo y alertas. `0` lo desactiva |
| `CONTROL_RETENTION_DAYS` | `7` | Días de muestras guardadas |
| `CONTROL_LOG_BUFFER` | `2000` | Registros del backend en memoria |
| `CONTROL_REQUESTS_PER_MINUTE` | `120` | Límite por administrador en `/api/control` |
| `CONTROLLER_SOCKET` | vacío | Socket del controller en el backend. Vacío: sin control de servicios |
| `CONTROLLER_ACTION_TIMEOUT` | `180` | Segundos por servicio para llegar al estado pedido |
| `CONTROLLER_PORT` | `8003` | Página de recuperación (solo `127.0.0.1`) |
| `CONTROLLER_SERVICES` | `ollama,nexaro-executor,nexaro-backend` | Lista cerrada, en orden de arranque |
| `CONTROLLER_SETTLE_SECONDS` | `3` | Tiempo en marcha exigido a un servicio sin healthcheck |
| `NETWORK_STATUS_PATH` | `/network/status.json` en compose | Instantánea del agente de Tailscale. Vacío: módulo desactivado |
| `NETWORK_STALE_SECONDS` | `180` | Antigüedad a partir de la cual el panel no da por buenos los datos |
| `NETWORK_KNOWN_DEVICES` | vacío | Tus equipos (nombre en Tailscale); los demás se marcan y abren una alerta |
| `NEXARO_NETWORK_ROOT` | `~/NEXARO-Network` | Carpeta del agente en Windows, montada en solo lectura en el backend |
| `NEXARO_BACKUP_ROOT` | `~/NEXARO-Backups` | Carpeta de copias, montada en solo lectura en el controller |

## 11. Límites conocidos

- **Restaurar desde la interfaz:** no disponible a propósito (sección 8). NEEDS_HUMAN si se quiere
  en el futuro: requiere decidir cómo parar el backend, verificar y restaurar sin perder datos.
- **Cancelar ejecuciones de agentes:** no disponible; el ejecutor no ofrece cancelación segura.
- **Temperatura:** no disponible en Docker Desktop.
- **CPU del backend:** necesita cgroup v2 (lo hay en Docker Desktop); fuera de un contenedor no hay
  dato.
- **Logs del backend:** en memoria; se pierden al reiniciar.
- **VERIFY:** el controller se ha probado con Docker Engine en Linux (definición real de
  `compose.yaml`, imagen de prueba con el mismo código y los mismos permisos de directorios). La
  imagen real del `Dockerfile` no se pudo construir en ese entorno y Docker Desktop para Windows
  queda por confirmar en el equipo del usuario.
