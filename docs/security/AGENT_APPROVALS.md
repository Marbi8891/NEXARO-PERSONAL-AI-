# Aprobaciones de operaciones de agentes (APEX M2)

Decisión: [ADR-0050](../decisions/0050-agent-approvals-server-side.md). Código: `products/agent_runtime/approvals.py` y `apps/api/nexaro_api/routers/agent_approvals.py`.

## Rutas

| Ruta | Quién | Qué |
|---|---|---|
| `POST /api/projects/{id}/approvals` | sesión + `Origin` | Pide una aprobación `pending` (`tool`, `operation`, `params`, `ttl_seconds`). Proyecto ajeno: 404. |
| `GET /api/approvals[?status=]` | sesión | Lista las propias. |
| `GET /api/approvals/{id}` | sesión | Una propia; ajena: 404. |
| `POST /api/approvals/{id}/approve` y `/reject` | sesión + `Origin` | Decide una pendiente propia, una sola vez y antes de caducar. Si no está pendiente: 409. |

No existe ruta para consumir una aprobación: el servidor llama a `approvals.consume(db, id, Operation(...))` antes de ejecutar.

## Garantías y pruebas

| Garantía | Prueba |
|---|---|
| Rechazo por defecto (pendiente, inexistente o rechazada) | `test_request_is_pending_and_authorizes_nothing`, `test_unknown_approval_is_denied`, `test_rejected_approval_cannot_be_used` |
| Uso único / replay | `test_approved_operation_is_consumed_exactly_once`, `test_concurrent_consumers_only_one_wins` (8 hilos, 1 gana) |
| Vinculada a la operación exacta | `test_any_change_to_the_operation_is_denied`: parámetros, `..`, campo extra, operación, herramienta y proyecto |
| Forma canónica (el orden de las claves no importa) | `test_key_order_does_not_change_the_canonical_operation` |
| Otro usuario no ve, decide ni usa | `test_another_user_cannot_see_decide_or_use_it`, `test_another_user_cannot_see_or_decide` (API) |
| Caducidad | `test_expired_approval_cannot_be_decided_nor_used`, `test_ttl_is_bounded` |
| Inmutable en la base de datos | `test_database_refuses_to_change_an_approved_operation` (trigger) |
| `approved=true` del cliente sin efecto | `test_client_cannot_self_approve_with_a_flag` |
| Sin consumo por HTTP | `test_there_is_no_http_route_to_consume` |
| Sesión y `Origin` | `test_mutations_need_origin_and_session`, `test_api_keys_cannot_reach_approvals` |
| PostgreSQL | `tests/integration/test_postgres_schema.py` aplica la migración en un servidor real y compara con SQLite |

## Límites conocidos

- **Aprobación del propio solicitante.** La persona que aprueba es la misma que pidió la operación: su agente actúa en su nombre. La garantía es que **el agente (el modelo) no puede aprobar**, porque solo una sesión de navegador con `Origin` válido decide. Si se quisiera aprobación por un tercero (cuatro ojos en una organización), haría falta una política nueva.
- **Sin interfaz.** Hoy se decide por la API; falta la pantalla.
- **Sin consumidor.** Ningún ejecutor consume aprobaciones todavía (llegará con M3).
