# Triaje de PR abiertas — 2026-12-13

- **Fuente:** API pública de GitHub (`search/issues`, `is:pr is:open`): **81 PR abiertas**, consultadas
  el 2026-12-13 a las 21:30 (Europe/Madrid). Contenido analizado con `refs/pull/N/head`.
- **Base:** `main` en `3408380`. Migración más alta en `main`: **0025** (`iam`).
- **Ensayo de integración:** rama local `rehearsal/integration-2026-12-13` (no publicada) con #173,
  #172, #171, #175, #170, #163 y #176 fusionadas y migraciones renumeradas (ver §5).
- Este documento **no cierra ni fusiona nada**: propone. Lo marcado NEEDS_HUMAN decide el propietario.

> **Actualización 2026-12-13, 23:30:** grupo A integrado en `main` con la PR #177 (merge `fa3972d`),
> con CI completa en verde. Se fusionaron #173, #172, #171 (incluye #140), #175 (con 3 commits de
> arreglo), #170 (incluye #167), #163, #176 y #50–#55. Se cerraron #171, que GitHub no marcó sola, y
> #168. Numeración real en §5. Quedan abiertas 64 PR de los grupos C y D.

## 1. Resumen

| Grupo | PR | Acción propuesta |
|---|---|---|
| A. Listas para integrar | 6 + 6 de Dependabot | Fusionar en el orden de §5 |
| B. Arreglar antes | 1 (#175) | Corregir Mypy y 2 tests |
| C. Superadas o contenidas en otra | 25 | Cerrar, o dejar que se cierren al fusionar la PR que las contiene |
| D. Decisión del propietario | 43 | Agrupadas por línea de producto (§4) |

Datos clave:

- **49 de 81** tienen conflicto textual con `main`.
- **39** llevan más de 200 commits de retraso (la mayoría abiertas el 1–5 de diciembre).
- Ninguna PR abierta tiene ya todo su contenido en `main` (comprobado comparando el árbol resultante).

## 2. Grupo A — listas para integrar

| PR | Qué hace | Base | Migración | ADR | Ensayo |
|---|---|---|---|---|---|
| #173 | Intentos de login reservados de forma atómica | main −10 | — | — | ✔ |
| #172 | Claves de API limitadas a los permisos efectivos del rol | main −10 | — | — | ✔ |
| #171 | pip vendorizado sin CVE de msgpack (**contiene #140**, Python 3.13-slim) | main −33 | — | — | ✔ |
| #170 | Prompt Packs M1 + correcciones (**contiene #167**) | main −10 | 0026 → renumerar | — | ✔ |
| #163 | NEXARO AI 3.0: valoración, búsqueda híbrida, BM25, documentos de proyecto (+numpy) | main | 0026, 0027 → renumerar | 0057–0059 | ✔ |
| #176 | Agente NEXARO Writer: perfiles de estilo | main | 0026 → renumerar | 0057 → **0060** | ✔ |
| #50–#55 | Dependabot (actions, chromium, grupo python, ruff, pytest, pytest-cov) | hasta −245 | — | — | No ensayadas: rebase y CI |

Seguridad primero: #173 y #172 cierran huecos reales de autenticación y autorización.

**Aviso #171/#140:** subir la imagen a `python:3.13-slim` con CI en 3.12 y `pgserver==0.1.4` sin
rueda para 3.13 deja de validar PostgreSQL en local. CI sigue en 3.12: no bloquea, pero hay que
alinear versiones en M9.

**Aviso #163:** añade `numpy==2.5.5` a `requirements/base.txt` (búsqueda vectorial, ADR-0058). Es la
primera dependencia pesada de ejecución: justificada en su ADR; revisar el tamaño de la imagen.

**Lección de proceso:** «sin conflicto» no es «lista». #171 fallaba por sí sola el job `docker`: Trivy
marcaba CVE-2025-47273 en el SBOM que trae pip 26.3.1. Era un falso positivo, documentado en
`.trivyignore` con caducidad. A partir de ahora, el triaje revisa también la CI de cada PR.

## 3. Grupo B — arreglar antes

**#175 `fix/cloud-budget-atomic-reservations`** (base de los presupuestos de M5). Comprobado en su
propia rama, sin mezclar con nada:

- Mypy: 2 errores en `apps/api/nexaro_api/gateway.py:36-37` (`float | None` pasado a `ModelPrice`).
- Tests: fallan `test_breaker.py::test_exhausted_cloud_budget_does_not_spend_the_half_open_probe` y
  `test_gateway.py::test_concurrent_cloud_calls_cannot_reserve_the_same_budget`.

No se fusiona hasta tener CI verde. Su migración toma el número que quede libre al fusionar.

## 4. Grupo C — superadas o contenidas

| PR | Motivo | Acción |
|---|---|---|
| #167 | Contenida en #170 | Se cierra al fusionar #170 |
| #140 | Contenida en #171 | Se cierra al fusionar #171 |
| #168 | Valoración de respuestas: misma funcionalidad y tests que #163, con migración 0024 y ADR 0052 (ambos ocupados en `main`) | Cerrar a favor de #163 |
| #158 | Contenida en #159 | Va con #159 |
| #153 | Contenida en #160 | Va con #160 |
| #112 | Contenida en #122 | Va con #122 |
| #143, #144 | Contenidas en #145 y #146 | Van con la cadena PLD |
| #60, #62, #63 | Contenidas en la cadena #64/#66 y #80→#92 | Van con su cadena |
| #61 | Contenida en #82 | Va con #82 |
| #69–#76 | Cadena del IDE: todas contenidas en #77 | Van con #77 |
| #80, #83, #89 | Contenidas en #91/#92 | Van con #92 |
| #93 | Runtime de agentes con `approved: true` del cliente; ADR-0050 la descarta expresamente («no fusionar») y M1–M3 APEX la sustituyen | **Cerrar** |
| #78 | Reclama ADR 0042, que en `main` ya es «ai-engineering-patch-engine-sandbox» | VERIFY y cerrar si está superada |

## 5. Orden de integración propuesto y numeración

El ensayo demuestra que estas PR solo chocan entre sí en el registro de `migrations.py`, en el test
`test_migration_numbering_keeps_messages_and_conversations` y en el índice de ADR. Resultado del ensayo
con las siete fusionadas: **Ruff OK, 1764 tests pasan, 2 fallan (los de #175), 72 comprobaciones E2E
OK**; Mypy solo con los 2 errores de #175.

Orden recomendado (la migración se numera al fusionar, ADR-EAP-003). **Aplicado:** #175 se arregló y
entró en 4.º lugar, así que la numeración final de `main` es la de la tabla siguiente:

| Orden | PR | Migraciones resultantes | ADR resultantes |
|---|---|---|---|
| 1 | #173 | — | — |
| 2 | #172 | — | — |
| 3 | #171 | — | — |
| 4 | #175 | 0026 `cloud_budget_reservations` | — |
| 5 | #170 | 0027 `prompt_packs` | — |
| 6 | #163 | 0028 `message_feedback`, 0029 `project_documents` | 0057, 0058, 0059 |
| 7 | #176 | 0030 `writing_style_profiles` | **0060** (renumerada) |
| 8 | Dependabot #52, #53, #54, #55, #50, #51 | — | — |
| 9 | Enterprise M2 | **0031** o la siguiente libre | serie `ADR-EAP` |

Al renumerar hay que tocar, además del `.sql` (los dos dialectos) y `migrations.py`, las aserciones de
`tests/security/test_conversation_isolation.py` y las referencias «ADR-0057» **solo** de la PR que cambia
de número (en el ensayo, `products/writing/style_profiles.py` y los dos `.sql`).

ADR reclamados por PR del grupo D, reasignados para cuando se integren: #160 → 0061/0062, #164 → 0063,
#169 (ZIP) → 0064 y sin la 0052, #165 → 0065. Las PR antiguas que reclaman huecos libres de `main`
(0041, 0043–0046, 0048) pueden conservarlos; la 0042 de #78 no.

## 6. Grupo D — decisión del propietario

Por línea de producto, con lo que cada una aporta a la plataforma de agentes:

| Línea | PR | Estado | Relación con Enterprise | Recomendación |
|---|---|---|---|---|
| NEXARO MEMORY | #157 (docs), #159 (⊃ #158) | Conflicto; migraciones 0024–0025 | **Alta**: memoria de agentes (AGENT_PLATFORM_DESIGN §7) | Rebase después del grupo A; antes de M6 |
| Runtime UI | #139 | Conflicto | **Alta**: semilla del Command Center (M8) | Rebase antes de M8 |
| Auditorías APEX | #130, #120 | Sin conflicto (docs) | Media: compatibles con M1 | Fusionar como documentación |
| AI Council / Learning | #160 (⊃ #153) | Conflicto; migración 0024 | Media: precedente de agregación multi-modelo (M3) | Decidir en M3 |
| NEXARO CODE / Patch Engine | #154, #155, #152 y la cadena antigua #80→#92 | Conflicto; **tres versiones** del mismo motor con migraciones distintas | Media: herramienta `workspace.write` futura | Elegir **una** (la más reciente es #154) y cerrar las demás |
| Code Validation Engine | #64, #66 (⊃ #60–#63), #81, #82 | 245 commits atrás; migración 0023 ocupada | Media: verificación de resultados (M7) | Rehacer sobre `main` o cerrar |
| NEXARO IDE escritorio | #77 (⊃ #69–#76), #68 | 245 atrás; 10 PR apiladas | Baja: otro producto (cliente Windows) | Congelar; cerrar si no es prioridad |
| Router Rust | #111, #113, #116, #117, #118, #122 (⊃ #112), #79, #128 | Mayoría con conflicto | Baja | DECISION REVIEW: integrar con benchmark o congelar (auditoría R-11) |
| Python Learning Dashboard | #146, #145 (⊃ #143, #144) | Conflicto; migración 0026 | Ninguna | Rebase cuando toque; ADR 0054/0055 están libres |
| Studio 2.0 | #164 | Conflicto; 92 archivos de frontend | Alta para M8 (sistema de diseño) | Decidir antes de M8: condiciona todas las vistas nuevas |
| Prompt Library | #165 | Conflicto; ADR 0053 ocupado | Ninguna | Renumerar ADR |
| Archivos ZIP | #169 | Conflicto; arrastra la valoración antigua | Ninguna | Rebase sobre #163 solo con lo de ZIP |
| Android | #99, #100 | Conflicto | Ninguna | Congelar |
| Seguridad y correcciones pequeñas | #95 (SENTINEL en preguntas de documentos), #57 (InfoJobs), #119 (smoke), #59 (axe/WCAG) | 150–245 atrás | #95 alta (prompt injection) | Rebase y fusionar #95 y #59 pronto |
| Evaluación | #97 (ADR-0046 LangGraph/Promptfoo), #98 (piloto Promptfoo) | Sin conflicto | Media (M9) | Fusionar #97 como decisión; #98 en M9 |
| Gobierno y docs | #115, #113, #65, #58, #28 | Varias sin conflicto | Baja | Revisar y cerrar lo obsoleto (#58 ya lo está por fechas) |
| Fuera de alcance | #67 `c1-academy` | Sin conflicto | Ninguna | **VERIFY**: preparación de un examen C1 dentro de NEXARO Personal AI; probablemente pertenece a otro repositorio |

## 7. Ejecución posterior (2026-12-13, noche)

Aprobado por el propietario, ejecutado desde la sesión de la Fábrica (ADR-EAP-004).

**Cerradas sin fusionar, con comentario y sin borrar ramas:**

- #93: coincide con el grupo C.
- #83, #89, #154 y #155 (Patch Engine y plantillas de la Fábrica).

**Discrepancia con el §6:** el §6 recomendaba conservar #154. Se cerró porque su trabajo se portará a
las fases F3 y F5 de `SOFTWARE_FACTORY.md` sobre el motor de M4, y no como un motor aparte. Las cuatro
PR se pueden reabrir y sus ramas siguen intactas. #152 y la cadena #80 → #92 siguen abiertas: #91 y
#92 apuntan a la rama de #89, ya cerrada.

**Fusionadas en `main`:**

| PR | Migración | Notas |
|---|---|---|
| #181 | — | Carrera `-wal`/`-shm` en `/api/control/overview`, que hacía fallar el E2E de forma intermitente |
| #143 | — | `main` integrado en su rama. Conflicto de agentes integrados resuelto conservando `writer` y `milo` |
| #144 | **0031** `api_key_integration` | Antes era la 0026. `authenticate_api_key` conserva los scopes efectivos por rol (#172) y la atribución a la integración (ADR-0055). Control Center: pestañas Calidad, Conocimiento e Integraciones |

**Siguen abiertas:** #145 y #146, todavía sobre la rama de #144. Hay que cambiar su base a `main`
antes de integrarlas.

**Numeración resultante:** Enterprise M2 → **0032**, M4 → **0033**.

`docs/enterprise/MIGRATION_TRIAGE.md` (PR #179) se elimina: este documento es la única fuente del
triaje.

## 8. Limitaciones

- El estado abierto/cerrado se tomó de la API pública sin autenticar; el contenido, de las refs de git.
- El ensayo no incluye las PR del grupo D ni las de Dependabot.
- No se han ejecutado: tests de esquema PostgreSQL (sin `pgserver` en Python 3.13), Docker, navegador
  real, Terraform.
