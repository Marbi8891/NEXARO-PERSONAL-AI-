# Auditoría inicial y plan de mejora de NEXARO AI

**Fecha:** 2026-12-17  
**Base auditada:** `main` en `fa6c6959d75a4473feecdb87c3f06e862aa347ec`  
**Rama de trabajo:** `audit/product-improvement-baseline-2026-12-17`  
**Alcance:** revisión documental, estado de GitHub, CI visible y arquitectura publicada. No equivale a una auditoría de código completa ni a una prueba del despliegue local.

## 1. Estado verificado

- Repositorio público: `Marbi8891/NEXARO-PERSONAL-AI-`; rama predeterminada `main`.
- Último commit observado: `fa6c695`, integración de paridad Rust/Python del Circuit Breaker.
- En ese commit aparecen dos ejecuciones de GitHub Actions completadas correctamente: `CI` y `Optional Rust Python Breaker`.
- La consulta de estados combinados no devolvió estados adicionales.
- Se encontraron **81 pull requests abiertas** en la consulta del 17-12-2026. La mayoría están en Draft. El inventario incluye varias líneas de trabajo apiladas y ramas antiguas.
- La rama de arquitectura `architecture/rust-python-hybrid` conserva la dirección correcta: Python mantiene el plano de control y Rust se integra como motor especializado, detrás de interfaces y con fallback.

## 2. Hallazgos confirmados

### H-01. Documentación de la migración Rust/Python desactualizada

El documento `docs/architecture/RUST_PYTHON_MIGRATION.md` indica como base de referencia el SHA `66d31afffcc6116323f714e34bfbd1f7a5d7264c`, anterior al `main` auditado. La rama de arquitectura repite esa referencia. Esto puede inducir a revisar la integración contra una base antigua.

**Acción aplicada en la PR #208:** actualizar el SHA de referencia y distinguir el Circuit Breaker integrado del router Rust que sigue fuera del flujo de producción. Esta auditoría evita duplicar ese cambio.

### H-02. Documentación contradictoria sobre recuperación de contraseña

`SECURITY.md` afirma en sus controles que existe recuperación mediante enlace de un solo uso, pero en el apartado de límites indica que no existe recuperación de contraseña olvidada por falta de correo saliente.

ADR-0056 resuelve la diferencia: el flujo de recuperación está implementado, pero el backend de correo puede estar en modo `disabled`; en ese caso el envío por correo queda pendiente de configuración y se conserva la recuperación administrativa por CLI. La instalación local revisada por el propietario tenía SMTP deshabilitado.

**Acción aplicada en esta PR:** corregir `SECURITY.md` para separar el flujo de tokens, los modos `disabled`/`file`/`smtp`, la recuperación por CLI y la caducidad por inactividad definida en ADR-0056. No se incluyen credenciales ni se activa correo.

### H-03. Acumulación de pull requests y dependencias apiladas

La consulta encontró 81 PR abiertas. Entre los grupos identificables:
- Circuit Breaker Rust/Python: #183, #185, #194, #197 y #211, con reconstrucciones posteriores sobre `main`.
- NEXARO Training: #202–#207, con incrementos documentales y funcionales encadenados.
- Fábrica: #199 y #200.
- Router Rust: #79, #112, #116, #118 y #122.
- IDE: varias PR de fundación, emparejamiento, autenticación y cliente.

Hay PR que describen reconstrucciones para evitar bases obsoletas, por lo que no se deben fusionar en bloque ni asumir que el orden numérico equivale al orden de integración. Ya existe una auditoría de readiness en la PR #198, pero su baseline es del 14-12-2026 (68 PR abiertas) y su rama está 3 commits detrás de `main`; esta revisión actualiza el inventario a 81 PR abiertas.

Comparaciones directas contra `main` auditado:
- #212 (Prompt Architect), #210 (dependencias) y #211 (benchmark) parten del SHA actual de `main` y GitHub los marca mergeables. #210 tiene CI correcta; #211 tiene CI y workflow opcional Rust correctos. La primera CI de #212 falló en cuatro pruebas Python y una E2E: el nuevo ID con guion bajo no cumplía el patrón de la API y una prueba de privacidad confundía el ID con una filtración del prompt. Se corrigió a `prompt-architect` y se ajustaron las pruebas; la nueva CI está pendiente (run `50013268553`).
- #208 (documentación Rust/Python) y #202 (Training incremento 1) parten del `main` anterior inmediato y están 1 commit detrás.
- #203–#207 forman una cadena de Training apilada; no deben evaluarse como PR independientes.
- #158 (Memory Core) diverge con 24 commits propios y 226 commits de `main` por delante de su base; GitHub lo marca no mergeable.
- #153 (LinUCB) diverge con 10 commits propios y 242 commits de `main` por delante de su base; GitHub lo marca no mergeable.
- #164 (Studio 2.0) diverge con 7 commits propios y 193 commits de `main` por delante de su base; GitHub lo marca no mergeable.

Los conteos de divergencia son comparaciones de historial, no estimaciones de esfuerzo ni pruebas de incompatibilidad funcional.

**Acción:** inventariar cada PR por base, head, commits, archivos, estado de CI, dependencias, solapamientos y decisión (integrar, reconstruir, mantener en Draft o cerrar). No cerrar ni fusionar automáticamente.

### H-04. Capacidades del producto con estado desigual

README distingue capacidades implementadas de otras que son solo esquema o identidad de marca. En particular, indica que tareas y embeddings están solo en esquema, y que Finance/Business no tienen funcionalidad de producto. También señala que PostgreSQL no es todavía el motor de ejecución de la aplicación y que AWS/Terraform no se ha aplicado.

**Acción:** mantener esta distinción en la interfaz, documentación y roadmap. No presentar infraestructura planificada como disponible ni iniciar AWS o PostgreSQL como parte de esta mejora.

### H-05. Estado del AI Router y del entrenamiento

`packages/ai_gateway/router.py` declara que Python toma la decisión en producción y que las reglas se comparten con el crate Rust para paridad. La arquitectura híbrida establece que el router Rust no debe considerarse integrado en producción sin validación específica.

La documentación de NEXARO Training mantiene LinUCB aplazado hasta disponer de evaluación y criterios medibles. No conviene activar aprendizaje online ni modificar la selección de modelos por defecto antes de completar esa evaluación.

**Acción:** priorizar métricas reproducibles y modo sombra; conservar Python como implementación predeterminada. Cualquier activación de Rust o aprendizaje adaptativo requiere pruebas de paridad, calidad, latencia, memoria, fallback y rollback.

### H-06. CI de PROMPT ARCHITECT

La primera ejecución de CI de la PR #212 falló por incompatibilidad del identificador del agente con el esquema de `ChatRequest` y por expectativas de tests que no contemplaban el nuevo agente. La corrección usa `prompt-architect`, actualiza los registros esperados y hace que el test de privacidad inspeccione campos, no subcadenas del JSON. Una segunda CI (run 1825, sobre un SHA anterior al actual) detectó además formato Ruff y una clave JavaScript con guion sin comillas. Se corrigieron ambos problemas; el head actual aún no tiene una ejecución CI asociada. No se considera resuelto hasta validar ese SHA.

## 3. Plan de trabajo propuesto

### P0 — Baseline, documentación y control de cambios
1. Actualizar la referencia de la arquitectura Rust/Python. **Aplicado en la PR #208.**
2. Corregir la descripción de recuperación de contraseña y correo. **Aplicado en esta PR.**
3. Crear inventario de las 81 PR abiertas y sus dependencias. Pendiente.
4. Identificar ramas sin PR, ramas apiladas y ramas cuya base haya quedado obsoleta. Pendiente.
5. Mantener `main` sin cambios directos.

### P1 — IAM y recuperación de cuenta
1. Verificar las rutas y pruebas del flujo de recuperación.
2. Añadir una guía de configuración SMTP sin secretos.
3. Probar los modos `disabled`, `file` y `smtp` en entornos aislados.
4. Verificar expiración, un solo uso, respuesta genérica, revocación de sesiones y preservación de MFA.
5. Mantener el acceso administrativo por CLI documentado como procedimiento de emergencia.

### P2 — AI Router y modelos
1. Auditar clasificación, ranking, costes de cambio, memoria y disponibilidad.
2. Añadir o completar evaluación reproducible con casos representativos.
3. Comparar modelos instalados mediante latencia, tokens/s, memoria y calidad por tarea.
4. Probar fallback y modo sombra.
5. No habilitar LinUCB ni cambiar el modelo predeterminado hasta cumplir los criterios de aceptación.

### P3 — Memoria y agentes
1. Revisar las PR de Memory por consentimiento, aislamiento por propietario, exportación y borrado.
2. Revisar Agent Runtime por permisos mínimos, aprobación por operación, aislamiento y auditoría.
3. Verificar que herramientas y agentes no pueden saltarse autorización del backend.
4. No activar ejecución autónoma con efectos externos sin aprobación explícita.

### P4 — Experiencia de producto y rendimiento
1. Revisar navegación, accesibilidad, estados vacíos, errores y funcionamiento móvil.
2. Medir tiempos de arranque, primer token, respuesta completa y consumo de memoria.
3. Reducir duplicaciones de interfaz y mantener el frontend HTML/CSS/ES Modules.
4. No introducir frameworks o servicios nuevos sin una necesidad medida.

## 4. Criterios para aceptar una mejora

Cada PR debe:
- partir de una base actualizada y declarar dependencias;
- limitarse a un objetivo funcional;
- incluir pruebas positivas, negativas y de permisos cuando corresponda;
- pasar Ruff, Mypy, pruebas Python, frontend, seguridad y los workflows afectados;
- documentar cambios de configuración, migraciones y rollback;
- evitar secretos, datos reales y contenido sensible en logs;
- permanecer en Draft mientras falten pruebas o decisiones humanas;
- no modificar despliegues, datos ni servicios externos como efecto lateral.

## 5. Límites de esta auditoría

Esta revisión se ha realizado mediante metadatos de GitHub y lectura de archivos seleccionados en `main`. No se ha ejecutado la suite completa, no se han inspeccionado todos los diffs de las 81 PR, no se ha probado el despliegue local desde esta sesión y no se han verificado credenciales o servicios externos. Los hallazgos son una línea base inicial, no una certificación de seguridad ni de disponibilidad.

## 6. Siguiente incremento

La referencia Rust/Python está actualizada en la PR #208 y la documentación de recuperación está corregida en esta rama. El siguiente incremento es completar el inventario de PR y ramas, revisar sus dependencias y después abordar las pruebas IAM en entorno aislado. No se fusiona nada en `main` hasta revisar CI y dependencias.
