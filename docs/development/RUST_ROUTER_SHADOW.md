# Rust router: despliegue en sombra

## Objetivo

Comparar la implementación Rust con el router Python que hoy decide el modelo, sin cambiar la petición que recibe el proveedor.

## Modos

- `NEXARO_ROUTER_ENGINE=python` (predeterminado): solo Python.
- `NEXARO_ROUTER_ENGINE=rust_shadow`: Python calcula la decisión efectiva; Rust calcula una segunda decisión para comparar. El resultado Rust nunca modifica el modelo elegido.

No existe todavía un modo `rust` de producción. La configuración lo rechaza deliberadamente.

## Comportamiento del modo sombra

- Se ejecuta cuando el usuario selecciona el router (`model=router`), tanto en chat normal como en streaming, porque ambos flujos usan `PersonalAIService._resolve_model`.
- Si la extensión PyO3 no está disponible, Python continúa y se registra `router_shadow_unavailable`.
- Si Rust falla, Python continúa y se registra únicamente el tipo de error.
- Se comparan tarea, modelo, motivo y estado de fallback.
- Los logs no incluyen prompts, mensajes, datos personales ni identificadores.
- El gateway, los proveedores, las políticas, los límites, los reintentos y los fallbacks permanecen en Python.

## Activación en desarrollo

1. Integrar primero la PR #112, que aporta la extensión PyO3.
2. Instalar/compilar la extensión nativa en el entorno de desarrollo.
3. Configurar `NEXARO_ROUTER_ENGINE=rust_shadow`.
4. Reiniciar el backend.
5. Revisar métricas agregadas de `router_shadow_comparison`, `router_shadow_mismatch` y `router_shadow_unavailable`.

No activar este modo en producción todavía. La extensión no disponible no se considera una comparación válida.

## Condiciones para permitir Rust como decisor

- Paridad diferencial contra la implementación Python de referencia, no solo fixtures con resultados escritos a mano.
- Cobertura de clasificación, overrides, modelos instalados, fallback, motivos y tareas explícitas.
- Resultados repetibles sin discrepancias.
- Benchmarks reproducibles de latencia p50/p95, throughput, memoria y coste de serialización.
- Revisión de seguridad y autorización expresa antes de habilitar tráfico real.

La ejecución en sombra no demuestra por sí sola que Rust sea más rápido: añade trabajo adicional y solo sirve para medir equivalencia.
