# ROADMAP — NEXARO Personal AI

Actualizado: 2026-11-30. Única hoja de ruta vigente. Origen: auditoría técnica del 30-11-2026
(`docs/archive/AUDITORIA_TECNICA_2026-11-30.md`, §13-14). Los módulos APEX tienen su detalle en
`docs/APEX/MASTER_ROADMAP.md`. Las hojas de ruta anteriores están en `docs/archive/`.

Prioridades: P0 > P1 > P2 > P3. Cada tarea va en un PR pequeño con tests.

## P0 — Base y estabilización

| Tarea | Estado | Criterio de aceptación |
|---|---|---|
| CI en verde del Career Assistant (Bandit) | Hecho (#47) | Job `security` en verde |
| Configuración de Docker que respeta el `.env` (seguridad y límites) | Hecho (#48, #49) | Test que compara compose con `Settings` |
| Consolidar la documentación | Hecho (esta revisión) | Una fuente por tema; histórico en `docs/archive/` |
| Dependabot | Hecho (#49) | PR semanales agrupadas |
| Limpieza de ramas y PR antiguas | **Pendiente (decisión tuya)** | Lista en `docs/archive/RAMAS_Y_PR_2026-11-30.md` |
| Umbral de cobertura en CI | Pendiente | `--cov-fail-under` con el valor actual |

## P1

| Tarea | Criterio de aceptación |
|---|---|
| Accesibilidad verificada (axe en navegador real) | 0 violaciones serias/críticas en las vistas principales, en CI |
| Demo reproducible (`make demo` con datos de ejemplo) | Un tercero la levanta en < 10 min con el README |
| Historial de decisiones del Router y benchmark por tarea | Visible en Administración; informe por modelo y tarea |
| Suite de prompt injection (directa e indirecta) | Casos en CI con proveedor simulado |

## P2

- RAG: índice FTS5, embeddings locales, recuperación híbrida y evaluación (recall@k).
- Lista de modelos permitidos y política de datos por experiencia para la nube.
- Métricas persistentes y releases etiquetadas.

## P3

- Tool calling con 2-3 herramientas de solo lectura y aprobación humana para las que escriben.
- Trazas por petición.

## Aplazado

- Consensus Engine y Balance Loader como módulos propios (ver la auditoría, §16).
- Despliegue en AWS (el Terraform se valida, pero no se aplica).
