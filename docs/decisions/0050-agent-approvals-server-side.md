# ADR-0050: Aprobaciones de operaciones de agentes en el servidor

- **Estado:** Propuesta (PR pendiente de revisión)
- **Fecha:** 2026-12-06
- **Relacionado:** hallazgo R2 de `docs/security/AGENT_RUNTIME_RECONCILIATION_REVIEW.md` (PR #130); PR #93 (no fusionar); ADR-0049 (router)

## Contexto

La PR #93 aceptaba `approved: true` en el cuerpo de la petición y lo pasaba al ejecutor de herramientas. Una bandera del cliente no acredita una decisión humana ni sirve como política del servidor.

APEX necesita operaciones sensibles: escribir en el repositorio, ejecutar tests, abrir una PR. Ninguna puede ejecutarse sin una aprobación que no se pueda falsificar, reutilizar ni aplicar a otra operación.

## Opciones

| | Opción | Ventaja | Problema |
|---|---|---|---|
| A | Bandera del cliente (PR #93) | Trivial | No prueba nada; replay y cambio de parámetros libres |
| B | Token firmado (HMAC) entregado al cliente | Sin estado en el servidor | Uso único y revocación necesitan estado igualmente; rotación de clave; el token viaja |
| **C** | **Registro en la base de datos + digest SHA-256 de la operación canónica + consumo atómico** | Uso único y caducidad con un UPDATE condicional; auditoría; sin secretos nuevos | Una tabla y una migración (v23) |

## Decisión

**C.**

- **Tabla.** `agent_approvals` (migración 0023, SQLite y PostgreSQL) con:
  - id (UUID);
  - solicitante y proyecto;
  - herramienta, operación y parámetros canónicos;
  - digest SHA-256 de (versión, id, usuario, proyecto, herramienta, operación, parámetros);
  - estado (`pending` | `approved` | `rejected` | `used` | `expired`);
  - creación, caducidad, decisión y aprobador, y uso.
- **Pedir no autoriza nada.** La petición crea una aprobación `pending`. No hay campo `approved`: lo que envíe el cliente se ignora.
- **Decidir.** Solo la persona propietaria, con sesión de navegador y `Origin` válido. Las claves de API no llegan a estas rutas. Se decide una sola vez y nunca después de caducar.
- **Consumir.** Solo el servidor, justo antes de ejecutar: no hay ruta HTTP para ello. Recalcula el digest con la operación que va a ejecutar, lo compara en tiempo constante y hace `UPDATE ... SET status='used' WHERE status='approved' AND expires_at > now AND digest = ?`. Si dos procesos lo intentan a la vez, solo uno lo consigue (probado con 8 hilos).
- **La base de datos protege también.**
  - Un trigger impide cambiar herramienta, parámetros, digest o caducidad de una aprobación existente.
  - Otro trigger impide pedirla sobre un proyecto ajeno.
  - Borrar el proyecto borra sus aprobaciones (`ON DELETE CASCADE`).
- **Rechazo por defecto.** Sin aprobación, con una ajena, caducada, rechazada, ya usada, o con cualquier cambio de parámetros, herramienta, operación, proyecto o usuario: se deniega.
- **Auditoría.** `agent_approval.request`, `.approve` y `.reject` con herramienta, operación y digest. Los parámetros no se auditan.
- **Caducidad.** 10 minutos por defecto (de 30 s a 24 h).

## Consecuencias

- **Migración.** Desplegar esto aplica la migración 23 a la base persistente. El arranque hace una copia previa automática (`backup_before_migrations`), y conviene además la copia manual de siempre.
- **Colisión.** La PR #93 numera sus migraciones como 23 y 24. Si se porta algo de ella, debe renumerarse a partir de 24.
- **Sin ejecutores.** Aún no hay ninguno que consuma aprobaciones: el siguiente hito (M3, ejecución aislada) debe llamar a `consume()` dentro de la misma transacción que registra la operación.
- **Sin interfaz.** La de pedir y decidir aprobaciones queda pendiente (M5/M7).
