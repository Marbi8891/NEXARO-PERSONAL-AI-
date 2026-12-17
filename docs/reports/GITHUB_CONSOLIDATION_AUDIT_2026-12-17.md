# Auditoría de GitHub y plan de consolidación — NEXARO AI

**Fecha de consulta:** 2026-12-17  
**Repositorio:** `Marbi8891/NEXARO-PERSONAL-AI-`  
**Rama de auditoría:** `audit/github-consolidation-2026-12-17`  
**Base de trabajo:** `main` en `fa6c6959d75a4473feecdb87c3f06e862aa347ec`  
**Alcance:** lectura de metadatos de repositorio, ramas, PR, ejecuciones recientes de Actions y documentación seleccionada. No se han fusionado ni cerrado PR, ni eliminado ramas, ni cambiado workflows o protecciones.

## 1. Resumen verificado

| Indicador | Resultado |
|---|---:|
| Pull requests abiertas | 83 |
| PR en Draft | 68 |
| PR listas para revisión (no Draft) | 15 |
| PR con base `main` | 49 |
| PR con base distinta de `main` | 34 |
| Ramas devueltas por la API (paginación completa) | 216 |
| Ramas que no son head de una PR abierta | 133 |
| SHA observado de `main` | `fa6c6959d75a4473feecdb87c3f06e862aa347ec` |

La rama `main` es la rama predeterminada. El último commit observado es `fa6c6959d75a4473feecdb87c3f06e862aa347ec`. Las ejecuciones recientes de los workflows `CI` y `Optional Rust Python Breaker` asociadas a ese SHA finalizaron correctamente (run `49749407993` y `49749407944`).

`main` devuelve `protected: false`, `protection.enabled: false` y `required_status_checks.enforcement_level: off`. La consulta del endpoint de rulesets del repositorio devuelve una lista vacía. Con la información visible, no hay protección clásica ni rulesets de repositorio que exijan checks para `main`. Esto deja la rama expuesta a pushes directos y merges sin gates obligatorios.

## 2. Hallazgos y riesgos

### H-01 — CI falla en dos PR recientes por el mismo job

- PR #208, `docs/update-rust-python-migration-baseline`: run `50012979877`; job `quality` falló en la misma línea.
- PR #213, `audit/product-improvement-baseline-2026-12-17`: run `50013559202`; jobs `rust`, `security`, Terraform y `frontend` completaron correctamente; job `quality` falló en `mypy packages products apps`.
- PR #214, `fix/chat-conversation-scroll-2026-12-17`: run `50014662922`; el mismo job falló en la misma línea y con el mismo diagnóstico.
- Los logs completos de ambos jobs muestran: `products/personal_ai/service.py:169: error: Returning Any from function declared to return "Row" [no-any-return]`.
- La CI verde de `main` (run `49749407993`, 2026-12-16) instaló mypy `2.4.1` y terminó con `Success: no issues found in 184 source files`. Los runs de #213 y #214 instalaron mypy `2.5.0` y ambos detectaron el error anterior.
- La evidencia apunta a una incompatibilidad/diagnóstico nuevo al resolver la versión más reciente de mypy, no a cambios funcionales de #213 o #214: sus diffs no modifican `products/personal_ai/service.py`. No se ha probado aún si el error se debe a cambio de comportamiento de mypy, stubs o configuración.

**Acción:** tratarlo como fallo de calidad común del baseline/toolchain. Decidir entre corregir el tipado de la función en una PR específica o fijar temporalmente una versión compatible, con preferencia por corregir el tipo sin ocultar el chequeo. No reejecutar ni modificar PR ajenas como parte de esta auditoría.

### H-02 — Deriva de dependencias de desarrollo expone un fallo de tipado

La dependencia de desarrollo declara `mypy>=1.11`, sin límite superior. En la CI verde de `main` se instaló mypy `2.4.1`; en las CI del 17-12 se instaló `2.5.0`. La nueva versión informa un error en `products/personal_ai/service.py:169` (`no-any-return`), reproducido en las PR #213 y #214.

La PR #193 de Dependabot propone actualizar el mínimo de mypy, pero no fija una versión máxima y por tanto no evita que el resolver instale una versión posterior. La misma firma de error se reprodujo en #208 (run `50012979877`), además de #213 y #214. La solución preferida es corregir la anotación/retorno en el código fuente y mantener el typecheck estricto. Si el diagnóstico fuera un cambio incompatible de mypy, documentar una restricción temporal explícita y una fecha para retirarla.

### H-03 — Gran volumen de PR apiladas

Hay 83 PR abiertas y 68 siguen en Draft. Solo 49 apuntan directamente a `main`; el resto depende de ramas intermedias. Esto aumenta el riesgo de integrar en orden incorrecto o comparar diffs contra bases obsoletas.

Cadenas visibles que requieren revisión coordinada:

- **Training:** #202 → #203 → #204 → #205 → #206 → #207. Las PR usan bases encadenadas; revisar la secuencia completa y los estados de CI antes de integrar.
- **Project Factory:** #199 → #200.
- **Circuit Breaker:** #183 → #185 → #194; benchmarks #187 → #197, con reconstrucción posterior #211.
- **Router Rust:** #112 → #116; harness #118 y benchmark #122 dependen del adaptador.
- **Memory/Learning:** #158 → #159 y #153 → #160.
- **IDE:** #68 → #69 → #70 → #71 → #72 → #73 → #74 → #75 → #76 → #77; además #91/#92 dependen de plantillas de Project Factory.
- **Code Validation:** #60 → #61 → #62 → #63, con #64 y #66 dependientes de ramas intermedias y #80 sobre la API.
- **PLD:** #145 y #146 tienen como base `feat/pld-integration-admin`.

La flecha representa dependencia aparente por la rama base, no una aprobación para fusionar en ese orden. Debe confirmarse con commits, diffs y pruebas.

### H-04 — Inventario de ramas necesita depuración, no borrado automático

La API devolvió 216 ramas en tres páginas. 133 no aparecen como head de ninguna PR abierta. Esto no significa que estén abandonadas: puede haber backups, ramas locales publicadas, ramas de integración o trabajo sin PR.

**Acción:** clasificar cada rama por último commit, distancia respecto a `main`, existencia de PR cerrada/fusionada, referencias desde otras ramas y valor de recuperación. No borrar ninguna rama hasta tener esa evidencia y autorización.

### H-05 — `main` no tiene protección ni checks obligatorios

La respuesta de GitHub para `main` devuelve `protected: false`, `protection.enabled: false` y `required_status_checks.enforcement_level: off`. La consulta de rulesets del repositorio devuelve `[]`. No hay reglas visibles que obliguen a usar PR, revisión o checks antes de integrar cambios.

**Riesgo:** un push directo puede saltarse el proceso de revisión y CI. La auditoría no ha modificado la configuración. Se recomienda que el propietario active protección para `main` con PR obligatoria, al menos una aprobación (si trabaja con revisores), checks de calidad obligatorios y bloqueo de force-push y borrado. Esta configuración requiere una decisión y un cambio administrativo explícito.

### H-06 — Documentación histórica desactualizada

- `ROADMAP.md` todavía prioriza la consolidación inicial de `backup/macbook` y refleja decisiones de noviembre. Su prioridad ya no representa el estado actual de `main`.
- `AUDIT_REPORT.md` está fechado el 2026-11-22 y describe el estado histórico del repositorio. Debe conservarse como registro histórico, pero no usarse como baseline actual.
- `docs/architecture/RUST_PYTHON_MIGRATION.md` en `main` sigue citando el SHA antiguo `66d31aff...`. La PR #208 propone actualizarlo, pero su head actual `e887d88...` tiene un run CI fallido (`50012979877`); no asumir que la actualización está validada.
- La PR #213 ya propone una auditoría de producto, pero su CI está roja. Este documento amplía el foco a ramas y PR y no sustituye ni duplica cambios de producto.

## 3. Plan de consolidación propuesto

### P0 — Recuperar CI y establecer reglas de integración
1. Obtener y clasificar el error completo de mypy en #213 y #214.
2. Confirmar reglasets y protección de `main` desde una sesión con permisos de administración.
3. Activar protección de `main` desde Settings, con PR obligatoria, checks requeridos y bloqueo de force-push/deletion (requiere autorización del propietario).
4. Definir checks obligatorios mínimos: calidad Python (Ruff + mypy + pytest), frontend cuando haya cambios UI, seguridad cuando cambien dependencias/seguridad y Rust cuando se toque workspace/bindings.
5. Mantener `main` sin cambios directos.

### P1 — Triage de PR abiertas
Para cada PR: registrar objetivo, autor, head SHA, base SHA, edad, Draft, estado CI, archivos afectados, commits ahead/behind, conflictos, dependencias, solapamiento y recomendación. Etiquetar como:
- `INTEGRATE`: pequeña, base actual, CI verde y revisión completa.
- `REBASE`: cambio válido, pero base obsoleta.
- `STACK`: depende de otra PR y debe permanecer en la cadena.
- `DRAFT`: diseño o pruebas incompletas.
- `CLOSE_CANDIDATE`: duplicada o reemplazada, sujeto a confirmación del propietario.
- `INVESTIGATE`: falta evidencia suficiente.

No fusionar, cerrar ni convertir Draft en ready automáticamente.

### P2 — Reducir cadenas y duplicaciones
1. Resolver las cadenas de Circuit Breaker y Router comparando sus PR con lo ya integrado en `main`.
2. Revisar Training y Project Factory como series completas.
3. Revisar ramas IDE, Code Validation y PLD por solapamiento de archivos y commits compartidos.
4. Elegir una PR canónica por cambio; cerrar duplicados solo tras verificar que sus commits están contenidos o reemplazados.

### P3 — Inventario de ramas
1. Comparar ramas sin PR abierta con `main`.
2. Separar backups y ramas de recuperación de ramas de trabajo.
3. Identificar ramas fusionadas, ramas vacías respecto a `main`, y ramas obsoletas.
4. Solicitar confirmación antes de cualquier borrado.

## 4. Inventario de PR abiertas

El inventario refleja la respuesta de GitHub en la fecha de consulta. La columna de base permite identificar las PR apiladas. La etiqueta Draft/Ready es el estado de GitHub, no una evaluación de calidad.

| PR | Título | Head | Base | Estado | Actualizada |
|---:|---|---|---|---|---|
| [#214](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/214) | fix(chat): restore conversation scrolling and preserve manual position | `fix/chat-conversation-scroll-2026-12-17` | `main` | Draft | 2026-12-17 |
| [#213](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/213) | docs(audit): establish NEXARO improvement baseline | `audit/product-improvement-baseline-2026-12-17` | `main` | Draft | 2026-12-17 |
| [#212](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/212) | feat: add PROMPT ARCHITECT built-in assistant | `feature/prompt-architect-assistant` | `main` | Draft | 2026-12-17 |
| [#208](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/208) | docs(architecture): actualizar la referencia de la migración Rust/Python | `docs/update-rust-python-migration-baseline` | `main` | Draft | 2026-12-17 |
| [#211](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/211) | perf(breaker): portar benchmark al contrato Rust integrado | `perf/breaker-benchmark-mainline-20261216` | `main` | Draft | 2026-12-16 |
| [#210](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/210) | build(deps): consolidar actualizaciones de dependencias | `chore/deps-refresh-2026-12-16` | `main` | Draft | 2026-12-16 |
| [#202](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/202) | docs(training): incremento 1 — arquitectura, ADR-TRAIN-001/002 y catálogo de fuentes | `feat/training-increment-1-architecture` | `main` | Draft | 2026-12-16 |
| [#197](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/197) | perf(breaker): median summary, native Rust and contention in benchmark | `feature/breaker-benchmark-hardening` | `perf/circuit-breaker-benchmark-current` | Draft | 2026-12-15 |
| [#207](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/207) | Training increment 5 — core consolidation and guarded CPU planning | `feat/core-consolidation-training-engine` | `feat/training-increment-4-validation` | Draft | 2026-12-15 |
| [#206](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/206) | feat(training): implement dataset validation, quarantine and deterministic splits | `feat/training-increment-4-validation` | `docs/training-increment-4-validation` | Draft | 2026-12-15 |
| [#205](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/205) | docs(training): define increment 4 validation, quarantine and deterministic splits | `docs/training-increment-4-validation` | `feat/training-increment-3-datasets` | Draft | 2026-12-15 |
| [#203](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/203) | feat(eval): incremento 2 — evaluación comparativa a calidad del router | `feat/training-increment-2-evaluation` | `feat/training-increment-1-architecture` | Draft | 2026-12-15 |
| [#204](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/204) | feat(training): incremento 3 — Dataset Manager (catálogo, datasets y versiones) | `feat/training-increment-3-datasets` | `feat/training-increment-2-evaluation` | Draft | 2026-12-15 |
| [#200](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/200) | feat(factory): borradores de presupuesto con comprobaciones deterministas (QUOTE) | `feat/factory-quote-drafts` | `feat/factory-engagements-organization` | Draft | 2026-12-15 |
| [#199](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/199) | feat(factory): encargos ligados a una organización (ADR-EAP-004 §7) | `feat/factory-engagements-organization` | `main` | Draft | 2026-12-15 |
| [#195](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/195) | feat(ai-gateway): proveedor local opcional Colibrì (ADR-0061) | `feat/colibri-inference-provider` | `main` | Draft | 2026-12-15 |
| [#198](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/198) | docs(release): establish NEXARO 1.0.0 readiness baseline and scope | `release/1.0.0-readiness-audit` | `main` | Draft | 2026-12-14 |
| [#196](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/196) | feat(agents): Enterprise M3 — orquestador multiagente | `feat/enterprise-m3-orchestrator` | `main` | Draft | 2026-12-14 |
| [#194](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/194) | fix(breaker): validate threshold consistently in PyO3 binding | `feature/breaker-threshold-parity` | `feat/circuit-breaker-threshold-contract` | Draft | 2026-12-14 |
| [#193](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/193) | build(deps-dev): update mypy requirement from >=1.11 to >=2.4.1 in /requirements | `dependabot/pip/requirements/mypy-gte-2.4.1` | `main` | Ready | 2026-12-14 |
| [#192](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/192) | build(deps-dev): update python-hcl2 requirement from >=8 to >=8.2.0 in /requirements | `dependabot/pip/requirements/python-hcl2-gte-8.2.0` | `main` | Ready | 2026-12-14 |
| [#190](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/190) | build(deps-dev): update pip-audit requirement from >=2.7 to >=2.10.1 in /requirements | `dependabot/pip/requirements/pip-audit-gte-2.10.1` | `main` | Ready | 2026-12-14 |
| [#189](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/189) | build(deps): bump the python group in /requirements with 2 updates | `dependabot/pip/requirements/python-22d1004a96` | `main` | Ready | 2026-12-14 |
| [#187](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/187) | perf(breaker): add reproducible Python/Rust benchmark | `perf/circuit-breaker-benchmark-current` | `main` | Draft | 2026-12-14 |
| [#185](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/185) | fix(breaker): define shared threshold contract | `feat/circuit-breaker-threshold-contract` | `feature/circuit-breaker-parity-hardening` | Draft | 2026-12-14 |
| [#183](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/183) | fix(breaker): align PyO3 clock evaluation with Python reference | `feature/circuit-breaker-parity-hardening` | `main` | Draft | 2026-12-14 |
| [#146](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/146) | feat(history): improve NEXARO conversation manager | `feature/conversation-manager-ui` | `feat/pld-integration-admin` | Draft | 2026-12-13 |
| [#145](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/145) | feat(deploy): compose.pld.yaml para Python Learning Dashboard en Docker | `feat/pld-local-setup` | `feat/pld-integration-admin` | Draft | 2026-12-13 |
| [#164](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/164) | feat(frontend): NEXARO Studio 2.0 — sistema de diseño unificado, paleta de comandos y metadatos de ejecución | `feature/nexaro-studio-2.0` | `main` | Draft | 2026-12-13 |
| [#169](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/169) | feat(files): importar colecciones ZIP en Archivos | `feat/files-zip-import` | `feature/nexaro-capabilities-3.0` | Draft | 2026-12-13 |
| [#165](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/165) | docs(adr): proponer evolución de Prompt Library (ADR-0053) | `docs/adr-0053-prompt-library-2` | `main` | Draft | 2026-12-13 |
| [#118](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/118) | test(router): add advanced Python Rust differential harness | `test/router-advanced-differential-harness` | `feat/rust-router-pyo3-adapter` | Draft | 2026-12-13 |
| [#160](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/160) | feat(ai-council): add bounded multi-provider execution | `feat/nexaro-multi-ai-council-1.0` | `feat/nexaro-learning-engine-1.0` | Draft | 2026-12-10 |
| [#159](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/159) | feat(memory): require consent before remembering conversations | `feature/nexaro-memory-consent-v1` | `feature/nexaro-memory-core-v1` | Draft | 2026-12-10 |
| [#158](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/158) | feat(memory): add owner-scoped Memory Core v1 | `feature/nexaro-memory-core-v1` | `main` | Draft | 2026-12-10 |
| [#157](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/157) | docs(memory): define NEXARO MEMORY architecture v1 | `feature/nexaro-memory-architecture-v1` | `main` | Draft | 2026-12-10 |
| [#153](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/153) | feat(learning): add controlled LinUCB Learning Engine 1.0 | `feat/nexaro-learning-engine-1.0` | `main` | Draft | 2026-12-08 |
| [#152](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/152) | test(code): cover the integrated NEXARO CODE workspace | `feat/nexaro-code-web-workbench` | `main` | Draft | 2026-12-08 |
| [#128](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/128) | docs(architecture): propose intelligent model failover (ADR-0048) | `feat/model-failover-foundation` | `main` | Draft | 2026-12-07 |
| [#139](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/139) | feat(ui): project workspace card with approved, sandboxed execution (APEX M7) | `feat/agent-runtime-ui` | `main` | Draft | 2026-12-07 |
| [#130](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/130) | docs(apex): establish APEX Core 0.1 baseline audit | `feat/apex-core-01-baseline-audit` | `main` | Draft | 2026-12-06 |
| [#119](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/119) | fix(smoke): protect unrelated containers during isolated cleanup | `fix/smoke-cleanup-guard` | `main` | Draft | 2026-12-06 |
| [#79](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/79) | feat(router): complexity-aware model selection | `feat/nire-router-v2` | `main` | Draft | 2026-12-06 |
| [#116](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/116) | feat(router): add safe Rust shadow mode to Personal AI | `feat/rust-router-shadow-gateway` | `feat/rust-router-pyo3-adapter` | Draft | 2026-12-06 |
| [#112](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/112) | feat(router): add optional Rust PyO3 adapter | `feat/rust-router-pyo3-adapter` | `main` | Draft | 2026-12-06 |
| [#122](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/122) | perf(router): reproducible Python/Rust router benchmark | `perf/router-benchmark` | `feat/rust-router-pyo3-adapter` | Draft | 2026-12-06 |
| [#120](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/120) | docs(architecture): define NEXARO APEX OS baseline and Core 0.1 | `docs/apex-os-architecture-v1` | `main` | Draft | 2026-12-06 |
| [#117](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/117) | docs(router): plan safe reconciliation of PR #79 | `docs/router-reconciliation-plan` | `main` | Draft | 2026-12-05 |
| [#115](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/115) | chore: establish NEXARO sprint governance | `chore/sprint-governance-v1` | `main` | Draft | 2026-12-05 |
| [#113](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/113) | docs(router): define Python/Rust parity contract v1 | `feat/router-parity-contract-v1` | `main` | Draft | 2026-12-05 |
| [#100](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/100) | feat(android): iniciar cliente nativo Kotlin y Compose | `feat/android-native-client` | `main` | Draft | 2026-12-04 |
| [#99](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/99) | feat(android): preparar PWA y acceso privado desde Android | `feat/android-pwa-access` | `main` | Draft | 2026-12-04 |
| [#82](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/82) | security(sandbox): replace Docker socket proxy with policy broker | `security/docker-api-broker` | `feature/code-validation-sandbox` | Draft | 2026-12-04 |
| [#98](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/98) | test(security): add local Promptfoo evaluation pilot | `test/promptfoo-local-pilot` | `main` | Draft | 2026-12-04 |
| [#97](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/97) | docs(architecture): define LangGraph and Promptfoo integration boundaries | `docs/agent-orchestration-evaluation-decision` | `main` | Draft | 2026-12-03 |
| [#95](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/95) | fix(security): inspect document questions with NEXARO SENTINEL | `security/sentinel-documents-ask` | `main` | Ready | 2026-12-02 |
| [#92](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/92) | feat(ide): connect NEXARO IDE to backend workspaces and Patch Engine | `feat/ide-patch-engine-integration-final` | `feat/project-factory-templates-rebased` | Draft | 2026-12-02 |
| [#91](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/91) | feat(ide): connect NEXARO IDE to backend Patch Engine | `feat/ide-patch-engine-integration-rebased` | `feat/project-factory-templates-rebased` | Draft | 2026-12-02 |
| [#81](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/81) | security(ai): add static code analyzer and backend guardrails | `security/ai-guardrails` | `main` | Draft | 2026-12-02 |
| [#80](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/80) | fix(db): sequence desktop migrations after Code Validation | `fix/integrate-desktop-migrations-after-code-validation` | `feature/code-validation-api` | Draft | 2026-12-02 |
| [#78](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/78) | docs(factory): diseñar Project Factory y AI Engineering | `feat/software-factory-phase-2-3-design` | `main` | Draft | 2026-12-02 |
| [#77](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/77) | feat(ide): replace manual pairing codes with backend approval links | `feat/ide-backend-device-approval` | `feat/ide-chat-ui` | Draft | 2026-12-02 |
| [#76](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/76) | feat(ide): add secure streaming chat panel | `feat/ide-chat-ui` | `feat/ide-device-chat-auth` | Draft | 2026-12-02 |
| [#75](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/75) | feat(chat): authorize desktop IDE with scoped device credentials | `feat/ide-device-chat-auth` | `feat/ide-device-secure-storage` | Draft | 2026-12-02 |
| [#74](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/74) | feat(ide): securely pair desktop account with NEXARO Core | `feat/ide-device-secure-storage` | `feat/ide-device-management-ui` | Draft | 2026-12-02 |
| [#73](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/73) | feat(ide): manage paired desktop devices from account settings | `feat/ide-device-management-ui` | `feat/ide-device-pairing-backend` | Draft | 2026-12-02 |
| [#72](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/72) | feat(auth): add desktop device pairing backend | `feat/ide-device-pairing-backend` | `docs/ide-desktop-auth-design` | Draft | 2026-12-02 |
| [#71](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/71) | docs(ide): design device authentication for NEXARO IDE | `docs/ide-desktop-auth-design` | `feat/ide-local-core-connection` | Draft | 2026-12-02 |
| [#70](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/70) | feat(ide): connect desktop to local NEXARO AI Core | `feat/ide-local-core-connection` | `feat/nexaro-ide-desktop-mvp` | Draft | 2026-12-02 |
| [#69](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/69) | feat(ide): add first Windows desktop workbench | `feat/nexaro-ide-desktop-mvp` | `main` | Draft | 2026-12-02 |
| [#68](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/68) | docs(ide): define NEXARO IDE architecture and roadmap | `docs/nexaro-ide-architecture` | `main` | Draft | 2026-12-02 |
| [#67](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/67) | feat(c1-academy): foundation for C1 exam preparation | `feature/c1-academy-foundation` | `main` | Ready | 2026-12-02 |
| [#66](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/66) | feat(code-validation): delete completed validation results | `feature/code-validation-delete` | `feature/code-validation-api` | Draft | 2026-12-01 |
| [#65](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/65) | docs(audit): technical findings for NEXARO AI (2026-12-01) | `audit/nexaro-2026-12-01` | `main` | Draft | 2026-12-01 |
| [#63](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/63) | Code Validation Engine: API, persistencia y métricas (fase 5) | `feature/code-validation-api` | `feature/code-validation-self-correction-loop` | Ready | 2026-12-01 |
| [#61](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/61) | Code Validation Engine: sandbox de ejecución con nexaro-runner (fase 3) | `feature/code-validation-sandbox` | `feature/code-validation-self-correction` | Ready | 2026-12-01 |
| [#64](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/64) | Code Validation Engine: evaluación con el modelo real y corrección del presupuesto de contexto | `feature/code-validation-eval` | `feature/code-validation-api` | Ready | 2026-11-30 |
| [#62](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/62) | Code Validation Engine: bucle de autocorrección (fase 4) | `feature/code-validation-self-correction-loop` | `feature/code-validation-sandbox` | Ready | 2026-11-30 |
| [#60](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/60) | Code Validation Engine: auditoría, continuidad del router y validación estática (fases 1-2) | `feature/code-validation-self-correction` | `main` | Ready | 2026-11-30 |
| [#59](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/59) | feat(a11y): auditoría axe en Chromium real y correcciones WCAG | `feat/a11y-axe` | `main` | Ready | 2026-11-30 |
| [#58](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/58) | chore: documentación unificada, inventario de ramas y Dependabot agrupado | `chore/maintenance` | `main` | Ready | 2026-11-30 |
| [#57](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/57) | fix(career): no tomar la página de bloqueo de InfoJobs por la oferta | `fix/career-js-wall` | `main` | Ready | 2026-11-30 |
| [#28](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/28) | ci: add Windows quality validation | `ci/windows-quality` | `main` | Ready | 2026-11-25 |

## 5. Ramas sin PR abierta asociada

Estas ramas no aparecen como head en el conjunto de PR abiertas consultado. No se clasifican como obsoletas ni se propone eliminarlas sin revisar historial, PR cerradas y dependencias.

- `architecture/rust-python-hybrid` — `bc61697d2bde`
- `audit/github-consolidation-2026-12-17` — `fa6c6959d75a`
- `backup/macbook` — `69f95b7f417b`
- `backup/thinkpad` — `175d1ab286f8`
- `chore/rust-build-hygiene` — `f4b6bd63743c`
- `claude/coding-agent-hardening` — `37caf7a8bf8a`
- `claude/project-thread-3nd08p` — `8cdaaa437e09`
- `claude/project-thread-17a30v` — `250c13cb1790`
- `claude/prompt-library-id-xss` — `4dc3dc58c703`
- `claude/prompt-library-module` — `f957e6476995`
- `dependabot/docker/python-3.15-slim` — `6714ae0c9318`
- `dependabot/pip/requirements/pre-commit-gte-4.7.0` — `c3d5b9031b8b`
- `dependabot/pip/requirements/pytest-cov-gte-7.1.0` — `4d990c3f290d`
- `dependabot/pip/requirements/python-5195b5d7cd` — `edd232335dbe`
- `dependabot/pip/requirements/ruff-gte-0.17.6` — `9a8674fadecc`
- `docs/apex-audit` — `806ed17030b3`
- `docs/apex-implementation-report` — `e132690a4947`
- `docs/application-documentation` — `170d0f312f07`
- `docs/enterprise-software-factory` — `b1166ccbba77`
- `docs/product-repository-transformation` — `8b5e332b16fa`
- `docs/rust-breaker-adapter-design` — `5896f2bc70f3`
- `feat/admin-personal-space` — `059ed1db1df5`
- `feat/agent-runtime-approvals` — `94f5edb45a92`
- `feat/agent-runtime-execution` — `c016bfb7cf14`
- `feat/agent-runtime-executor` — `64479f407147`
- `feat/agent-runtime-foundation` — `887b9bb0d4c6`
- `feat/agent-runtime-workspace-api` — `93f5f80dfa4a`
- `feat/agentes-organizacion` — `fe64907a1d26`
- `feat/agentes-persistentes` — `0f6de4c2f47b`
- `feat/apex-core-01-workspace-isolation` — `1515efd943db`
- `feat/backup-agent-workspaces` — `f9bc7eac3f4e`
- `feat/brand-identity-refresh` — `f1566f83dd1c`
- `feat/career-assistant` — `deead0861da8`
- `feat/control-center` — `4ae3f6b3cb02`
- `feat/enterprise-m1-architecture-contracts` — `e64c9b9c69da`
- `feat/enterprise-m2-agent-registry` — `d08ed616412a`
- `feat/enterprise-m4-task-engine` — `1f9be25e939d`
- `feat/enterprise-m6-tool-registry` — `7c6f78257fbc`
- `feat/enterprise-m6b-mcp-containers` — `1d78fa48122a`
- `feat/experience-agents` — `1a1b4fe68102`
- `feat/factory-f1-audit` — `47c2c9706d2f`
- `feat/frontend-redesign` — `636a0adae9e9`
- `feat/iam-admin-recovery` — `1cdafbcd5285`
- `feat/iam-control-alerts` — `58e4169294c5`
- `feat/iam-foundation` — `290cc964d204`
- `feat/iam-frontend` — `6146a4e0ba4c`
- `feat/iam-mfa` — `cad8a03e7ece`
- `feat/iam-passkeys` — `0c942ba8dba5`
- `feat/ide-patch-engine-integration` — `61c67b6f6508`
- `feat/ide-patch-engine-integration-v2` — `fe4283c1eb1a`
- `feat/local-integration` — `c8017f2f2f89`
- `feat/model-management` — `721b0c93c5a9`
- `feat/model-registry` — `46199943ecda`
- `feat/natural-writing-engine` — `2a9576f53a35`
- `feat/nexaro-ai-platform` — `080f0777ffd8`
- `feat/nexaro-chat-attachments` — `8befd994e0d1`
- `feat/nexaro-code-patch-engine-rebase` — `646bbea8a32a`
- `feat/nexaro-dashboard-entry` — `f65cd28f0fb1`
- `feat/nexaro-ecosystem-integration` — `7949d332f162`
- `feat/nexaro-file-storage` — `fbbefc942ccc`
- `feat/nexaro-sentinel-prompt-injection` — `d65c3edb1c2a`
- `feat/nexaro-studio-frontend` — `493f850627ab`
- `feat/nexaro-writer-enterprise` — `7b1b7a8ba834`
- `feat/nexaro-writing-datalab` — `edd60ef65f51`
- `feat/ollama-cache-metrics` — `4988080caa77`
- `feat/optional-rust-breaker-extension` — `5a6a2d352bd4`
- `feat/patch-engine-backend` — `abc405930dcf`
- `feat/pld-integration-admin` — `d95366cac469`
- `feat/pld-service-integration` — `473e50edfd28`
- `feat/project-factory-templates` — `5e1f222fc55d`
- `feat/project-factory-templates-rebased` — `2911dda137eb`
- `feat/project-factory-templates-v2` — `6bb8ffb5558b`
- `feat/prompt-catalogue-es` — `0d91536c0b41`
- `feat/python-learning-dashboard-agent` — `65ecaea11a60`
- `feat/renombrar-conversaciones` — `c3facc856e6d`
- `feat/rust-ai-router` — `832bad92e88e`
- `feat/rust-circuit-breaker` — `bd85e3a460b4`
- `feat/rust-workspace-foundation` — `716a3a6fb29c`
- `feat/sandbox-docker-api-broker` — `3bd49646da4f`
- `feat/seleccion-modelo` — `ad1d50beb7d3`
- `feat/self-awareness-capability-registry` — `a90a9627adbc`
- `feat/software-factory` — `6ef49382c370`
- `feat/topic-aware-model-routing` — `b8deb6b92d52`
- `feat/training-increment-5-cpu-lora` — `557f502fc5bd`
- `feature/agent-hub-foundation` — `594a0536d1a3`
- `feature/auth-password-recovery-smtp` — `49255df2e948`
- `feature/nexaro-capabilities-3.0` — `dc738adf3b3b`
- `feature/nexaro-design-system` — `175d1ab286f8`
- `feature/obsidian-readonly-connector` — `10e40812dfe5`
- `feature/prompt-library-mvp` — `7c162cb4e4dc`
- `feature/prompt-packs-m1-rebased` — `3005a8f593b9`
- `feature/prompt-packs-m1` — `f1534f165c14`
- `feature/python-breaker-shared-fixture-20261208` — `52ca16e1422e`
- `feature/real-coding-agent` — `a92b48567b94`
- `feature/tailscale-private-network` — `866c28f1f114`
- `feature/tutor-mode` — `69f95b7f417b`
- `fix/account-menu` — `f27c903a0af3`
- `fix/ai-error-diagnostics` — `083a5a1b9ad7`
- `fix/api-key-scope-role-bound` — `e63dd8a5ee3d`
- `fix/atomic-login-rate-limit` — `b5a8c6b91059`
- `fix/backup-missing-image` — `cd54a19624dd`
- `fix/breaker-single-half-open-probe` — `ebd4ab57ba13`
- `fix/cloud-budget-atomic-reservations` — `4cd0ad1a3789`
- `fix/copia-antes-de-migrar` — `cadc301a514c`
- `fix/docker-pip-vendored-msgpack` — `507a6d9accd5`
- `fix/e2e-chat-return-race` — `668c1ec84564`
- `fix/executor-data-volume-check` — `a53418db238f`
- `fix/feedback-copy-test-selector` — `d3e6e3554571`
- `fix/prompt-library-ci-trigger` — `1ccef0bcc14e`
- `fix/prompt-packs-validation-ci` — `a3ed3d36d4e6`
- `fix/router-pin-general-model` — `ce816ad73524`
- `fix/system-status-wal-race` — `e1b8929f4639`
- `fix/windows-bash-tests` — `4f74e181e96c`
- `funding/initial-strategy-2026-11` — `72019a6461d1`
- `integration/block-1` — `b068994ee013`
- `integration/circuit-breaker-mainline-20261216` — `715c9072b0c1`
- `integration/nexaro-code-tailnet` — `83b54ba96fb1`
- `integration/phase-1-security-foundation` — `e2865aac2e15`
- `main` — `fa6c6959d75a`
- `nexaro-v1-full` — `fe26be14b09e`
- `perf/cache-stable-history` — `c1b5a02bbbdb`
- `perf/router-sticky-model` — `a5fe4ecdbda6`
- `perf/rust-breaker-benchmark` — `e8f9688ab06c`
- `perf/rust-breaker-benchmark-main` — `84859298fc19`
- `refactor/breaker-factory-injection` — `f45b289184c8`
- `refactor/nexaro-platform` — `3497a03320fa`
- `roadmap/v2-audit-plan` — `4d505172336b`
- `security/agent-runtime-audit` — `5ff189b03403`
- `security/conversation-isolation` — `95d1e1b11935`
- `security/hardening` — `4d98ebc5ec78`
- `security/nexaro-sentinel-hardening` — `7eb3044536f7`
- `security/patch-engine-boundary` — `aa5cb7f6ddf7`
- `test/conversation-latency-bench` — `8d97df88fb54`

## 6. Limitaciones

- No se ejecutó el repositorio localmente ni se clonó para correr la suite completa.
- No se inspeccionaron los diffs completos de las 83 PR.
- No se recuperaron los logs detallados del fallo mypy; solo el job y el paso que fallaron.
- La protección clásica y los rulesets sí se consultaron mediante los metadatos de la rama y el endpoint de rulesets; el resultado fue protección desactivada y lista de rulesets vacía.
- La clasificación de cadenas se basa en los campos `base.ref` y `head.ref`; requiere comparar commits y diffs antes de integrar.
- No se modificó `main`, no se fusionó ni cerró ninguna PR y no se borró ninguna rama.

## 7. Próximo paso técnico

Resolver el fallo compartido de mypy y después construir una matriz de triage de PR por commits, CI, diffs y dependencias. Esta rama contiene únicamente documentación de auditoría; las correcciones funcionales deben ir en ramas específicas y PR separadas.
