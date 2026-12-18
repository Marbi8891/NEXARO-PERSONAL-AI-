# Informe de implementación: Colibrì como proveedor de inferencia

- **Fecha:** 2026-12-14
- **Rama:** `feat/colibri-inference-provider` (sobre `main`)
- **Decisión:** [ADR-0061](../decisions/0061-colibri-inference-provider.md) · **Auditoría:**
  [COLIBRI_INTEGRATION_AUDIT.md](../audits/COLIBRI_INTEGRATION_AUDIT.md) · **Guía:**
  [docs/providers/COLIBRI.md](../providers/COLIBRI.md)

## Resumen por nivel de verificación

| Pieza | Implementado | Probado con mocks | Probado contra servidor Colibrì | Pendiente |
|---|---|---|---|---|
| `ColibriProvider` (complete, stream SSE, health, modelos, detalles, cargados) | Sí | Sí (53 tests) | Sí, servidor real 2.4.0 con **motor falso** | Inferencia con modelo real |
| Traducción de errores (404 modelo, 429, 503, 4xx/5xx, stream incompleto, inválidos) | Sí | Sí | 404 `model_not_found` y 401 sí | 429/503 reales del motor |
| Cancelación (cierre de conexión) | Sí | Sí | Sí: la ranura se libera en ~0,02 s en vez de ~12 s | — |
| Configuración (doble activación, URL solo local, clave opcional) | Sí | Sí (35 tests) | — | — |
| Registro en el Gateway (`build_gateway`) | Sí | Sí | Sí (Gateway → servidor real) | — |
| Cortacircuitos, reintento, timeout, respaldo Ollama↔Colibrì, modelo fijado, uso | Reutilizados | Sí | — | — |
| Inventario y router (Colibrì principal) | Sin cambios de código | Sí | — | Router multi-proveedor (propuesta) |
| API de chat y streaming de punta a punta | Sin cambios de código | Sí | — | — |
| Docker | `compose.colibri.yaml` (override) | `docker compose config` | — | Arranque real con `coli serve` |

**No se ha probado con un modelo real**: este entorno no tiene GPU ni pesos de Colibrì (los modelos
ocupan decenas o cientos de GB). La prueba está preparada (`COLIBRI_TEST_BASE_URL`, ver guía).

## 1. Estado inicial
Clon limpio de `main` @ `1252d3b`; sin rama previa de Colibrì; ninguna PR abierta toca
`providers/`, `build_gateway` ni `KNOWN_PROVIDERS`. Suite completa antes de tocar nada (Python 3.13,
sin `pgserver`): **1919 passed, 40 skipped**.

## 2. Arquitectura encontrada
Ver la auditoría. Lo decisivo: un único punto de registro (`build_gateway`), contrato `ChatProvider`
con capacidades opcionales por duck typing, y selección de modelo/router limitada al proveedor
principal.

## 3. Archivos modificados
| Archivo | Cambio |
|---|---|
| `packages/nexaro_core/config/settings.py` | `colibri` en `KNOWN_PROVIDERS`; `COLIBRI_ENABLED/BASE_URL/MODEL/API_KEY`; `local_base_url_error()`; validación |
| `apps/api/nexaro_api/gateway.py` | Rama `colibri` en `build_gateway` |
| `pyproject.toml` | Marcador `colibri` para pruebas opcionales |
| `.env.example`, `README.md`, `ARCHITECTURE.md`, `DEPLOYMENT.md`, `docs/development/ROUTER.md`, `docs/decisions/README.md` | Documentación |

## 4. Archivos nuevos
`packages/ai_gateway/providers/colibri/{__init__,provider}.py`, `compose.colibri.yaml`,
`scripts/colibri_contract_server.py`, `tests/unit/test_colibri_provider.py`,
`tests/unit/test_colibri_settings.py`, `tests/integration/test_colibri_gateway.py`,
`tests/integration/test_colibri_live.py`, ADR-0061, auditoría, guía y este informe.

## 5. Decisiones técnicas
1. Proveedor propio, no «OpenAI genérico»: solo parámetros y errores verificados en Colibrì 2.4.0.
2. Doble activación (`COLIBRI_ENABLED` + `AI_PROVIDER_ORDER`), como la nube con `AI_ALLOW_CLOUD`.
3. URL validada como local al arrancar; sin redirecciones; Colibrì fuera de `CLOUD_PROVIDERS`.
4. Sin `COLIBRI_TIMEOUT_SECONDS`: el timeout es el de la política (evita duplicarla).
   **Diferencia con lo pedido**: también el puerto por defecto (8000, el real de `coli serve`, no
   8080) y `COLIBRI_MODEL` en lugar de `COLIBRI_DEFAULT_MODEL` (convención de `OLLAMA_MODEL`).
5. 429/502/503/504 como indisponibilidad (reintento + cortacircuitos).
6. Sin gestión de modelos ni embeddings.
7. `compose.yaml` intacto (respeta que `AI_PROVIDER_ORDER` no llegue al contenedor); Docker vía
   override. Sin servicio Colibrì en Compose (no hay imagen fijable; necesita pesos y hardware).
8. Router multi-proveedor **no implementado**: exige cambiar contratos; queda como propuesta.
9. Sin cambios en Rust, `router_rules.json` ni fixtures compartidos.

## 6. Pruebas ejecutadas y 7. resultados reales

| Comando | Resultado |
|---|---|
| `pytest tests/unit/test_colibri_provider.py tests/unit/test_colibri_settings.py tests/integration/test_colibri_gateway.py` | 107 passed |
| `COLIBRI_SOURCE_DIR=…/colibri/c pytest -m colibri tests/integration/test_colibri_live.py` (Colibrì `3f367b9`, 2.4.0) | 5 passed, 1 skipped (sin servidor con modelo) |
| `pytest --ignore=tests/frontend` (suite completa) | **2026 passed, 46 skipped** (antes 1919/40; +107 nuevos, +6 opcionales saltados) |
| `ruff check .` / `ruff format --check .` | Sin errores |
| `mypy packages products apps` | Local: sin errores con `--python-version 3.12` (con 3.10 el stub de numpy de este entorno falla antes de analizar). En CI, con la configuración del repo: OK |
| `bandit` sobre los archivos tocados | Sin hallazgos |
| `cargo fmt --check`, `cargo clippy -D warnings`, `cargo test --workspace` | OK (Rust no se ha modificado) |
| `scripts/router_fuzz.py --cases 2000` | 0 diferencias Python/Rust |
| `docker compose config` (base y con `compose.colibri.yaml`) | Válidos; sin `COLIBRI_MODEL` el override se niega con mensaje claro |

No ejecutado aquí: pruebas del frontend en Chromium (`tests/frontend/run.sh`; no hay cambios de
frontend) y la validación de PostgreSQL con `pgserver` (no instalable en este entorno). Ambas
corren en CI.

## 8. Fallos detectados durante el trabajo
- Un 302 se trataba como respuesta inválida: ahora cualquier no-2xx es un error HTTP con su estado.
- La primera prueba de cancelación miraba el contador `cancelled` de Colibrì: con el motor falso,
  Colibrì cuenta la petición como `completed`. Se cambió a medir la ocupación de la ranura.
- Hallado en la auditoría (no corregido, fuera de alcance): `compose.yaml` no pasa
  `AI_PROVIDER_ORDER`, `/api/health` dice `"ollama"` siempre y el mensaje de proveedor caído nombra a
  Ollama.

## 9. Riesgos pendientes
| Riesgo | Estado |
|---|---|
| Inferencia real, rendimiento y memoria con Colibrì | **VERIFY** en el equipo con el modelo |
| La validación de URL comprueba texto, no DNS | Documentado; un DNS local hostil podría apuntar un nombre `.local` a otra IP |
| Cola llena (429) puede abrir el cortacircuitos con mucha carga | Documentado; ajustable con `AI_BREAKER_THRESHOLD` |
| Router no compara Ollama y Colibrì a la vez | Propuesta en ADR-0061 |
| Mensaje final `assistant` continúa el turno en Colibrì | NEXARO no lo envía hoy |
| Textos de `/api/health` y error de proveedor nombran a Ollama | Pendiente de decisión (contrato público) |

## 10. Compatibilidad con Ollama
Sin cambios en `OllamaProvider`, `compose.yaml` ni en el servicio `ollama`. Con la configuración
por defecto el código nuevo no se instancia (`test_default_gateway_has_no_colibri`,
`test_ollama_only_configuration_never_calls_colibri`) y la suite previa pasa entera.

## 11. Compatibilidad con Rust
No se toca `crates/`, `router_rules.json` ni `contracts/fixtures`. Paridad del router comprobada.

## 12. Activación
Ver [guía §3](../providers/COLIBRI.md#3-conectarlo-con-nexaro): `COLIBRI_ENABLED=true`,
`COLIBRI_MODEL`, `AI_PROVIDER_ORDER=ollama,colibri` (o `colibri,ollama`); en Docker,
`-f compose.colibri.yaml`.

## 13. Rollback
`COLIBRI_ENABLED=false` y `AI_PROVIDER_ORDER=ollama` (o `docker compose -f compose.yaml up -d`).
Sin migraciones. Para retirar el código: revertir la PR.

## 14. Estado de CI
Commit `e3e1537`, workflow **CI**:

| Ejecución | Resultado |
|---|---|
| `push` (run 49304100510) | Todo verde: quality (ruff, mypy, pytest con cobertura y PostgreSQL real), frontend, rust, security, docker, terraform |
| `pull_request` (run 49304145525), intento 1 | `frontend` falló por un timeout en `tests/frontend/e2e.mjs` («primeros fragmentos», streaming con el proveedor simulado del frontend). No toca código de esta rama y el mismo commit pasó en el run `push` |
| `pull_request`, intento 2 (solo trabajos fallidos) | Todo verde |

El fallo del intento 1 parece intermitente (**VERIFY** si se repite en otras PR).

## 15. Estado de la PR
[#195](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/195), **draft**, contra `main`, sin
fusionar. Fusión y despliegue pendientes de revisión y autorización.
