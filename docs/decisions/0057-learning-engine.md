# ADR-0057: NEXARO Learning Engine 1.0

- **Estado:** Propuesta de implementación en rama
- **Fecha:** 2026-12-08
- **Ámbito:** AI Router y aprendizaje contextual

## Contexto
NEXARO ya clasifica tareas, evalúa inventario real y descarta candidatos incompatibles. El uso de modelos se registra, pero no hay feedback explícito ligado a decisiones de enrutamiento.

## Decisión
Añadir LinUCB disjunto como capa opcional de reordenación de candidatos. Python conserva el plano de control. El router sigue siendo responsable de clasificación, preferencias, compatibilidad y filtros. Learning Engine solo puede elegir entre candidatos ya autorizados.

La política comienza en collecting y requiere entrenamiento y publicación explícita por un administrador. No sustituye preferencias ni overrides. Si la política falla, se conserva la decisión del router.

## Datos
Se guardan metadatos de decisión, vector contextual, candidatos, modelo base/seleccionado y rating 1..5. No se guardan prompts ni respuestas. Cada usuario solo puede valorar sus propias decisiones una vez.

## Consecuencias
- Migración SQLite versionada.
- Sin dependencias nuevas.
- Sin cambios en gateway, proveedores ni contratos Rust.
- Mínimo de cinco ratings y publicación administrativa.
- La interfaz de rating del chat queda fuera de esta entrega; se expone el contrato API.

## Riesgos
Los ratings pueden ser escasos o sesgados. La política no se activa automáticamente y puede deshabilitarse inmediatamente.
