# Triage de migraciones entre PR abiertas (ADR-EAP-003)

- **Fecha:** 2026-12-13, 22:00 (hora de Madrid)
- **Base:** `main` en `3408380`, con migraciones contiguas de la 0001 a la 0025.
- **Fuente:** API de GitHub (`pulls?state=open` y `pulls/{n}/files`). Se han revisado 70 PR
  abiertas; 18 añaden migraciones.
- **Estado:** orden de fusión (C) y cierres aprobados por el propietario el 2026-12-13. Las fusiones las hace él.

## Restricción técnica

`run_migrations` exige que las versiones sean exactamente `1..N`:
`packages/nexaro_core/database/migrations.py`, línea 178.

**Dos PR no pueden tener el mismo número.** Cada fusión, después de la primera, obliga a la
siguiente PR a renumerar. Renumerar es mecánico:

1. Renombrar los dos ficheros: `sqlite/` y `postgresql/`.
2. Cambiar la entrada de la migración en `platform_migrations()`.
3. Volver a pasar la paridad de PostgreSQL.

**Regla propuesta:** el número se fija al fusionar, no al abrir la PR. La PR que se fusiona primero
se queda con el número; las demás se rebasan sobre `main` y toman el siguiente libre.

## A. Activas: abiertas o tocadas hoy contra `main`

Todas reclaman la 0026.

| PR | Migraciones | Estado en GitHub | Nota |
|---|---|---|---|
| #175 Presupuesto cloud atómico | 0026 | borrador, `unstable` | Arreglo de un fallo; pequeña (+505/−46) |
| #170 Prompt Packs (arreglos) | 0026 | borrador, `clean` | Contiene #167 entera más 9 commits (API `compare`: ahead 9, behind 0) |
| #167 Prompt Packs M1 | 0026 | lista, `unstable` | Sustituida por #170: se cierra al fusionar #170 |
| #176 NEXARO Writer | 0026 | borrador, `clean` | — |
| #163 Capacidades 3.0 | 0026, 0027 | borrador, `unstable` | Dos migraciones; tiene PR hijas (#168, #169) |
| #144 Integración PLD (cadena #143 → #144) | 0026 | borrador; #143 en `dirty` | #143 tiene conflictos con `main` |

## B. Antiguas: reclaman números que `main` ya usa (≤ 0025) o vienen de la cadena del 2 de diciembre

| PR | Migraciones | Propuesta |
|---|---|---|
| #93 Runtime de operaciones | 0023, 0024 | **Cerrar.** ADR-0050 la marca «no fusionar»; la sustituyen las aprobaciones de `main` |
| #63 → #64/#66 Code Validation | 0023 | Rehacer sobre `main` o cerrar. Su sandbox choca con ADR-0051 (#61 usa un proxy del socket de Docker) |
| #72 → #77 → #80 Dispositivos del IDE de escritorio | 0023–0025 | Decidir si el IDE de escritorio sigue vivo. Si sigue, rehacer con números nuevos |
| #83, #89, #154, #155 Patch Engine y plantillas de la Fábrica | 0024–0029 | **No fusionar.** Hay cuatro versiones del mismo trabajo. Se portan a las fases F3 y F5 de [SOFTWARE_FACTORY.md](SOFTWARE_FACTORY.md) |
| #153 Learning Engine | 0024 (solo SQLite) | Le falta la migración de PostgreSQL: incumple la paridad (ADR-0005) |
| #158 → #159 Memory Core | 0024, 0025 | Rehacer sobre `main` si se mantiene MEMORY (#157) |

## C. Orden de fusión propuesto para el grupo A

| Turno | PR | Migración resultante | Motivo |
|---|---|---|---|
| 1 | #175 | 0026 | Arreglo de un fallo, pequeño y sin dependencias |
| 2 | #170 (cierra #167) | 0027 | `clean`, ya revisada |
| 3 | #176 | 0028 | `clean` |
| 4 | #163 (+ #168, #169) | 0029, 0030 | La mayor; mejor rebasarla una sola vez |
| 5 | #143 → #144 | 0031 | Primero hay que resolver los conflictos de #143 |
| — | EAP M2 (Agent Registry) | la siguiente libre | Se escribe con la 0026 y se renumera al rebasar |

**ASSUMPTION:** el orden prioriza los arreglos y las PR limpias. Si tienes otras prioridades de
producto, solo cambian los números; las reglas siguen siendo las mismas.

## D. Ejecutado (2026-12-13)

Cerradas sin fusionar, con un comentario en cada una y sin borrar las ramas: #93, #83, #89, #154 y
#155.

**Consecuencia:** #91 y #92 (IDE ↔ Patch Engine) tienen como base la rama de #89, que se ha
cerrado. Su destino va con la decisión sobre el IDE de escritorio.

## E. Pendiente de decisión (NEEDS_HUMAN)

1. Las PR del grupo B que siguen abiertas (#63/#64/#66, #72 → #80 con #91/#92, #153 y #158/#159):
   cerrar o rehacer.
2. Al fusionar cada PR del grupo A, la siguiente se rebasa y renumera. No se renumera por
   adelantado: con un hueco en la numeración, `run_migrations` falla y el CI se pondría en rojo.
