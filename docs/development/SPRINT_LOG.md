# Registro de sprints NEXARO AI

Este documento conserva los objetivos y resultados de cada sprint. No sustituye a los issues ni a las PR.

## Sprint 01 — Estabilización de contratos híbridos

- **Fechas propuestas:** 7–18 de diciembre de 2026.
- **Objetivo:** cerrar una base verificable para la evolución Python/Rust sin activar cambios de runtime prematuros.
- **Estado:** planificado; sujeto a aceptación de la política.

### Alcance propuesto

1. **PR #112 — adaptador Rust/PyO3**
   - Completar CI de la extensión y pruebas del motor avanzado.
   - Corregir discrepancias demostradas contra la semántica Python.
   - Mantener el adaptador opcional y desconectado del gateway.
2. **PR #113 — contrato de paridad**
   - Revisar contrato y fixtures con el comportamiento Python vigente.
   - Definir la batería diferencial que se ejecutará contra ambas implementaciones.
3. **PR #79 — router Python**
   - Preparar un plan de reconciliación por archivo/commit frente a main.
   - Identificar solapamientos y conflictos; no hacer rebase destructivo ni fusionar automáticamente.
4. **Gobernanza**
   - Aplicar las plantillas y registrar decisiones, bloqueos y resultados.

### Fuera de alcance

- Activar Rust en el gateway o producción.
- Fusionar PR #79, #112 o #113 sin revisión y CI verde.
- Reescribir la rama divergida de #79 sin un plan de recuperación verificable.
- Desplegar infraestructura cloud o incurrir en costes.

### Criterios de cierre

- CI de #112 completado y resultados documentados.
- Diferencia entre pruebas de contrato y paridad diferencial explicada.
- Plan seguro de reconciliación de #79 documentado.
- Ninguna activación de Rust sin paridad, benchmarks y autorización.
- Revisión del sprint con tareas terminadas, pendientes y bloqueos.

### Revisión de cierre

Pendiente. Registrar aquí fecha, resultados reales, incidencias y acciones del siguiente sprint.
