# ADR-EAP-003: Numeración de migraciones y ADR entre ramas

- **Estado:** Aceptada el 2026-12-13. Triage y orden de fusión aprobados: [MIGRATION_TRIAGE.md](../enterprise/MIGRATION_TRIAGE.md)
- **Fecha:** 2026-12-13
- **Relacionado:** ADR-0005, `docs/enterprise/TECHNICAL_AUDIT.md` §5.1–5.2

## Contexto

`run_migrations` exige versiones `1..N` sin huecos y verifica el checksum de las aplicadas. En
diciembre de 2026 cuatro ramas reclaman la migración `0026` (#144/#145/#146, #163, #167, #175), #160
reclama `0024` y #166 `0025` (ambas ocupadas en `main`). Los ADR sufren lo mismo (0054, 0055, 0057,
0058 reclamados por varias ramas).

Riesgo concreto: probar una rama contra la base real deja aplicada su `0026`. Si después se fusiona
otra `0026`, el backend se niega a arrancar («La migración 26 aplicada fue modificada»).

## Opciones

| | Opción | Problema |
|---|---|---|
| A | Seguir como ahora | Colisiones repetidas; renumerar a mano en cada fusión |
| **B** | **El número definitivo se asigna al fusionar; las ramas usan el siguiente libre y renumeran antes de fusionar** | Exige un rebase antes de fusionar (ya necesario por conflictos) |
| C | Migraciones con marca de tiempo | Cambia el runner y el test de paridad; rompe la regla «1..N» de ADR-0005 |

## Decisión propuesta

**B**, más tres reglas:

1. **Nunca** arrancar el backend de una rama con migraciones nuevas contra `/data/nexaro.db` real.
   Usar una copia (`DATABASE_PATH=./data/test-copy.db`).
2. Los ADR de líneas de trabajo largas usan un prefijo propio (`ADR-EAP-NNN`, como ya hacen
   `ADR-RUST-PYTHON-001` y `ADR-APEX-OS-001`) y no consumen la serie numérica general.
3. Orden propuesto para las ramas pendientes (**NEEDS_HUMAN**: depende de qué PR siguen abiertas):

| Migración | Rama | Motivo del orden |
|---|---|---|
| 0026 | #175 `fix/cloud-budget-atomic-reservations` | Sin conflicto, pequeña, base de los presupuestos de ejecución |
| 0027 | #167 `feature/prompt-packs-m1-rebased` | Sin conflicto |
| 0028 | #163 `feature/nexaro-capabilities-3.0` | Con conflicto, más grande |
| 0029 | cadena PLD #144 → #145 → #146 | Cadena de tres PR con conflicto |
| — | #160, #166 | Renumerar al rebasar; #166 parece sustituida por #167 (VERIFY) |
| siguientes | Enterprise M2/M4 | Después de las anteriores |

## Consecuencias

- El test existente (`versions == 1..N`) sigue detectando huecos y duplicados dentro de una rama.
- La colisión entre ramas no la detecta ningún test: esta regla es de proceso.
