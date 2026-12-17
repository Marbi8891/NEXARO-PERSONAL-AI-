# Matriz inicial de triage de pull requests

**Fecha:** 2026-12-17  
**Base de referencia:** `main` en `fa6c6959d75a4473feecdb87c3f06e862aa347ec`  
**Alcance:** triage de las líneas prioritarias; no equivale a revisar individualmente las 83 PR abiertas ni a aprobar cambios de producción.

## Criterios

- **Integrar tras revisión:** base actual, CI verde, diff acotado y sin dependencias pendientes.
- **Corregir y revalidar:** cambio útil, pero CI o calidad bloquea integración.
- **Integración secuencial:** PR apiladas; revisar la serie como una unidad y conservar el orden.
- **Reconstruir sobre main:** base antigua o historial divergente; no basta con que GitHub marque mergeable.
- **Mantener en espera:** decisión de producto, seguridad o arquitectura pendiente.
- **No cerrar automáticamente:** antigüedad, Draft o rama sin PR no demuestran que el trabajo sea prescindible.

## Matriz de decisión

| PR | Línea | Estado observado | Decisión provisional | Motivo / siguiente paso |
|---:|---|---|---|---|
| #214 | Scroll del chat | CI falla solo en quality/mypy; frontend y otros jobs pasan | Corregir y revalidar | El error común está en `products/personal_ai/service.py:169`, no en el cambio de scroll. Mantener el cambio frontend aislado. |
| #213 | Auditoría y SECURITY.md | CI falla en mypy | Corregir y revalidar | El contenido documental es útil; revisar la precisión de SECURITY.md y volver a ejecutar CI tras resolver mypy. |
| #212 | PROMPT ARCHITECT | CI falla en mypy; frontend, Rust, seguridad y Terraform pasan | Corregir y revalidar | Diff acotado (8 archivos). Revisar reglas del agente y comprobar pruebas después de arreglar el bloqueo común. |
| #211 | Benchmark Circuit Breaker | CI y workflow Rust opcional verdes; base SHA actual | Integrar tras revisión | Candidato preferente. Revisar harness nativo, métricas y que el workflow solo mida rendimiento; no activa Rust en producción. |
| #210 | Dependencias | CI verde; base SHA actual | Mantener en espera | Actualiza FastAPI, boto3, pip-audit y python-hcl2. El cambio `mypy>=2.4.1` sigue permitiendo 2.5.0, por lo que no corrige el fallo actual. |
| #193 | Dependabot mypy | Abierta, no Draft; mínimo >=2.4.1 | No integrar sola | La restricción es abierta y admite mypy 2.5.0. Resolver primero el tipado o definir una política de versiones coherente. |
| #208 | Docs Rust/Python | Base anterior a main; CI afectada por mypy | Reconstruir/revalidar | Contenido documental acotado. Actualizar contra main actual y validar el SHA de referencia antes de integrar. |
| #202–#207 | NEXARO Training | Cadena de PR apiladas; #206 CI verde; #207 falla ruff format | Integración secuencial | Orden: #202 → #203 → #204 → #205 → #206 → #207. No cambiar bases en bloque. Resolver el formato de #207 y revisar licencias, cuarentena, backups y migraciones antes de promover la serie. |
| #199–#200 | Project Factory | #200 depende de #199; ambas Draft | Integración secuencial | Revisar primero engagements/organización (#199), después presupuestos QUOTE (#200). Verificar permisos y límites multi-organización. |
| #183/#185/#194 | Circuit Breaker parity | Cadena antigua; #183 y #187 no mergeables | Reconstruir/comparar | Contrastar contra lo ya integrado en main y con #211. No fusionar la cadena histórica sin demostrar que conserva cambios únicos. |
| #187/#197 | Benchmark Circuit Breaker anterior | Cadena de benchmark antigua | Candidata a supersedida, pendiente de diff | #211 es una reconstrucción sobre main con workflow nativo. Comparar archivos y cobertura antes de proponer cierre. |
| #112/#116/#118/#122 | Router Rust/PyO3 | Bases antiguas; #112 no mergeable; PRs encadenadas | Mantener en espera y reconstruir | Python sigue siendo el plano de control. Confirmar paridad, modo sombra, fallback y beneficio medido antes de activar cualquier ruta de producción. |
| #153/#160 | Learning Engine / AI Council | #153 no mergeable; #160 apilada | Mantener en espera | La ADR-TRAIN-002 de #202 aplaza LinUCB por volumen insuficiente de feedback. Resolver la contradicción de producto antes de integrar. |
| #158/#159 | Memory Core y consentimiento | #158 no mergeable; #159 depende de ella | Reconstruir y revisión de privacidad | Revisar aislamiento por propietario, consentimiento, retención y borrado. No integrar solo por tener tests. |
| #68–#77 | IDE: arquitectura y pairing | Bases antiguas y múltiples dependencias | Reconstruir por capas | Separar documentación, autenticación de dispositivo, enlaces de aprobación y cliente. Revisar amenazas y permisos antes de conectar al backend. |
| #91/#92 | IDE Patch Engine | Dos PR grandes, misma base y alcance parecido; 43 archivos cada una | Comparar solapamiento | No integrar ambas. Determinar cuál contiene la implementación completa y qué commits únicos aporta la otra. |
| #60/#64/#66/#80 | Code Validation Engine | #60 no mergeable; #64/#66/#80 apiladas sobre API | Integración secuencial tras revisión de sandbox | Revisar primero API y validación; luego evaluación, borrado y secuenciación de migraciones. Verificar aislamiento del runner y que no se ejecute código fuera del sandbox. |
| #145/#146 | Integración PLD / conversación | Ambas dependen de `feat/pld-integration-admin`; #146 no mergeable | Mantener como dependientes | Validar primero la rama base de integración PLD. Después probar Compose y gestor de conversaciones sin asumir que están listos para main. |
| #164 | NEXARO Studio 2.0 | CI verde, pero no mergeable y base antigua | Reconstruir sobre main | Cambio grande (92 archivos). Dividir si es posible en sistema visual, command palette y metadatos de ejecución. |

## Hallazgos transversales

1. **Bloqueo mypy reproducible.** Las CI de #213, #214 y #212 instalan mypy 2.5.0 y fallan con `Returning Any from function declared to return "Row"` en `products/personal_ai/service.py:169`. El fallo no pertenece a los diffs de esas tres PR. #207 tiene además un fallo separado de `ruff format --check`.
2. **El cambio de dependencias no fija mypy.** #210 y #193 usan `mypy>=2.4.1`, que admite 2.5.0. No presentarlos como solución al bloqueo.
3. **Las PR apiladas deben revisarse por historial y contenido.** Que GitHub marque una PR como mergeable no demuestra que su base sea la adecuada ni que el diff acumulado sea el esperado.
4. **CI verde no equivale a autorización de despliegue.** #211 y #206 pasan sus workflows observados, pero siguen requiriendo revisión del diff y aceptación del alcance.
5. **No se ha hecho limpieza destructiva.** No se han cerrado PR, borrado ramas, cambiado bases, fusionado cambios ni alterado reglas de protección.

## Orden de trabajo recomendado

1. Resolver el fallo de tipado de mypy en una PR independiente, sin silenciar el chequeo.
2. Revisar e integrar de forma controlada #211 y #214 cuando vuelvan a estar verdes.
3. Validar #213 y #212 después de la corrección común.
4. Revisar secuencialmente Training y Project Factory, respetando dependencias.
5. Comparar las ramas históricas de Circuit Breaker y Router Rust con el estado ya integrado en main.
6. Abordar Memory, Learning, IDE, Code Validation y PLD por líneas separadas, con pruebas específicas de seguridad y migraciones.

## Límites de esta matriz

Esta matriz cubre las líneas prioritarias inspeccionadas en esta fase. No clasifica de forma concluyente todas las PR abiertas ni autoriza cierres, merges, cambios de base o borrado de ramas. Esas decisiones requieren inspeccionar el diff completo, commits, comentarios, revisiones y CI actual de cada PR.
