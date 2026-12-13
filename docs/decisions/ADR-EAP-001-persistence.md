# ADR-EAP-001: Persistencia de la plataforma de agentes

- **Estado:** Propuesta — **NEEDS_HUMAN** (decisión del propietario antes de M2)
- **Fecha:** 2026-12-13
- **Relacionado:** ADR-0005 (migraciones, multitenencia y PostgreSQL), ADR-0015 (SQLite WAL), `docs/enterprise/TECHNICAL_AUDIT.md` R-1

## Contexto

ADR-0005 dejó PostgreSQL validado **solo a nivel de esquema** y anotó que la capa de acceso a datos
«requiere su propia decisión». Esta es esa decisión, limitada al alcance Enterprise.

Hechos comprobados (M0):

- Todos los servicios reciben `sqlite3.Connection` y escriben SQL con marcadores `?`.
- Las migraciones existen en los dos dialectos y un test de paridad impide que diverjan.
- El despliegue real es un único nodo (ThinkPad T480 + Docker Compose + Tailscale).
- `RateLimiter` y el ejecutor ya asumen un solo proceso (ADR-0003, ADR-0051).

La plataforma de agentes añade escrituras concurrentes (tareas, pasos, mensajes) a una base con un
único escritor. Con WAL y `BEGIN IMMEDIATE`, eso aguanta decenas de escrituras por segundo: muy por
encima de lo que generará un modelo local en CPU.

## Opciones

| | Opción | Beneficios | Problemas | Coste |
|---|---|---|---|---|
| **A** | **SQLite en ejecución; código nuevo preparado para PostgreSQL** | Cero riesgo sobre la base viva; nada nuevo que operar; los tests actuales siguen valiendo | Un solo nodo; el despliegue multiinstancia queda aplazado | Bajo |
| B | PostgreSQL como motor ya en M2 | Desbloquea multiinstancia y RLS en ejecución | Hay que reescribir el acceso a datos de todos los módulos (marcadores, filas, transacciones) y migrar datos reales; ningún cliente lo exige hoy | Alto |
| C | Híbrido: solo las tablas nuevas de agentes en PostgreSQL | Aprende PostgreSQL en un módulo acotado | Dos motores en ejecución, transacciones que no pueden cruzarlos (una aprobación y su ejecución deben ir en la misma), dos copias de seguridad | Medio, y complejidad permanente |

## Decisión propuesta

**A**, con estas reglas para que el paso a PostgreSQL sea mecánico cuando llegue:

1. Toda tabla nueva se escribe en los dos dialectos y entra en el test de paridad (regla ya vigente).
2. El SQL de cada agregado nuevo (registro, ejecuciones, pasos, mensajes) vive en **un único módulo**
   por agregado. No se añade un ORM ni una capa genérica de repositorios: solo se concentra el SQL.
3. Nada de funciones exclusivas de SQLite en consultas (p. ej. `json_extract` en filtros, `rowid`):
   lo que haga falta filtrar va en columnas.
4. Concurrencia con control optimista (`version`) y arrendamientos (`lease_expires_at`), que funcionan
   igual en los dos motores.

**Criterio de reapertura:** un segundo nodo de cómputo, un cliente que pague por el servicio alojado,
o más de ~5 % de peticiones de escritura esperando el bloqueo de SQLite en una medición real.

## Trade-offs

- Se renuncia a «Enterprise multiinstancia» como objetivo inmediato. Aislamiento por organización,
  RBAC, auditoría y aprobaciones sí son alcanzables en un solo nodo.
- El rate limiting distribuido y el pool de ejecutores quedan fuera hasta la reapertura.

## Consecuencias

- M2–M7 se implementan sobre SQLite con migraciones dobles.
- M10 (rendimiento y escalabilidad) incluye, si se reabre, la capa de acceso PostgreSQL.
