# ADR-EAP-003: Numeración de migraciones y ADR entre ramas

- **Estado:** Aceptada el 2026-12-13. Triaje y orden de fusión: [PR_TRIAGE.md](../enterprise/PR_TRIAGE.md)
- **Fecha:** 2026-12-13
- **Relacionado:** ADR-0005, `docs/enterprise/TECHNICAL_AUDIT.md` §5.1–5.2

## Contexto

`run_migrations` exige versiones `1..N` sin huecos y verifica el checksum de las aplicadas. El
2026-12-13, con `main` en la 0025, **14 PR abiertas** reclaman la `0026` (entre ellas #176, #175, #170,
#163, la cadena PLD #144–#146 y las del Patch Engine) y **23** reclaman números ya ocupados en `main`
(0023–0025). Los ADR sufren lo mismo: cinco PR reclaman la 0057, dos la 0052 y una la 0053, y estas dos
últimas ya existen en `main`.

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
3. Orden de integración de las PR abiertas a 2026-12-13: ver
   [`docs/enterprise/PR_TRIAGE.md`](../enterprise/PR_TRIAGE.md) §5. Lo valida un ensayo local con
   las siete PR fusionadas y renumeradas (las migraciones de `main` + 0026–0030). El triaje sustituye
   la tabla provisional de la primera versión de esta ADR, hecha sin conocer qué PR seguían abiertas.
   Aplicado el 2026-12-13 en la PR #177: `main` queda en la migración 0030.

## Consecuencias

- El test existente (`versions == 1..N`) sigue detectando huecos y duplicados dentro de una rama.
- La colisión entre ramas no la detecta ningún test: esta regla es de proceso.
