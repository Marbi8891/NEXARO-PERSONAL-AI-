# Diseño de integración del Circuit Breaker Rust con Python

Estado: propuesta, sin integración en runtime.

## Objetivo

Permitir que el gateway Python pueda delegar en el crate `nexaro-breaker` en una fase posterior, manteniendo el contrato público de `ai_gateway.breaker.CircuitBreaker`, la política del gateway y una ruta de fallback a Python.

Esta propuesta no activa Rust, no añade dependencias de ejecución y no cambia configuración, esquema, despliegue ni tráfico.

## Uso actual que debe preservarse

`Gateway` crea un breaker por proveedor y lo consulta desde:

- `_denial()`: después de comprobar política cloud y presupuesto. La llamada a `allow()` puede consumir la sonda semiabierta, por lo que debe seguir siendo la última comprobación antes de llamar al proveedor.
- `_attempt()`: gestiona reintentos de peticiones normales; los fallos de disponibilidad incrementan el contador.
- `stream()`: aplica la misma política a streaming. Una vez emitido contenido, un fallo se propaga y no se cambia a otra ruta.
- `describe()`: lee `state` y `failures` para el estado administrativo.

El adaptador no debe mover `allow()` antes de las comprobaciones de política/presupuesto ni mantener un bloqueo mientras se espera una operación asíncrona del proveedor.

## Contrato del adaptador

Mantener la interfaz Python que ya consume el gateway:

- `allow() -> bool`
- `failure() -> None`
- `success() -> None`
- `abandon_probe() -> None`: libera una sonda cancelada o no concluyente y reinicia el cooldown sin incrementar el contador de fallos.
- `state -> Literal["closed", "open", "half_open"]`
- `failures -> int`

El adaptador debe obtener el tiempo monotónico en el límite Python y pasarlo al núcleo Rust. El crate no debe leer reloj de pared ni depender de un runtime async.

Cada operación Rust debe ser breve y síncrona. Si el objeto puede compartirse entre hilos, proteger las transiciones con un mutex dentro del adaptador. Adquirir y liberar el bloqueo dentro de cada método; nunca conservarlo durante `await`, streaming o llamadas al proveedor. Los getters deben ser observacionales y no consumir la sonda.

## Semántica de la sonda semiabierta

Se adopta la regla de una sola sonda en curso, también con cooldown cero. Al superar el cooldown, la primera llamada a `allow()` reserva la sonda; las llamadas posteriores se rechazan hasta que esa sonda termine con `success()` o `failure()`. Mientras la sonda está en curso, `state` informa `open`, como ya hace Rust.

El breaker Python se ajusta a esta semántica con una reserva explícita de sonda y un bloqueo corto para proteger sus transiciones entre hilos. El contrato de gateway no cambia: `allow()` sigue ejecutándose después de las comprobaciones de política y presupuesto.

## Estrategia de integración gradual

1. Mantener `ai_gateway.breaker.CircuitBreaker` como implementación por defecto.
2. Añadir el adaptador como módulo opcional, importado de forma segura. Si la extensión no está instalada o falla su carga, usar Python.
3. Inyectar la fábrica del breaker en `Gateway` para pruebas; conservar Python como valor por defecto.
4. Ejecutar la misma fixture compartida contra Python y Rust para transiciones, umbrales, cooldown, fallo de sonda, éxito, lectura de estado y cooldown cero.
5. Añadir pruebas de concurrencia: muchas llamadas simultáneas a `allow()` tras el cooldown deben admitir como máximo una sonda.
6. Añadir pruebas de integración del gateway para política cloud, presupuesto, retries, rutas de fallback, streaming antes/después del primer fragmento, cancelación y `describe()`.
7. Habilitar Rust únicamente mediante inyección explícita en tests o un flag desactivado por defecto. No cambiar el valor por defecto hasta comparar resultados y aprobarlo.
8. Mantener una vía inmediata de vuelta a Python sin migración de datos ni cambios de configuración.

## Decisión técnica pendiente

La extensión Python/Rust (por ejemplo, PyO3 con empaquetado compatible con el proyecto) debe elegirse en una PR propia. El workspace actual no declara todavía dependencias de binding ni configuración de empaquetado Rust/Python. Esta PR de diseño no las introduce.

## Criterios para autorizar el runtime Rust

- Paridad de contrato acordada, incluido cooldown cero.
- Pruebas compartidas y de concurrencia verdes.
- Pruebas gateway normales y streaming verdes.
- Fallback Python probado cuando la extensión no está disponible.
- Sin cambios en políticas, esquema, despliegue o comportamiento del proveedor.
- Aprobación explícita antes de activar Rust fuera de tests.

## Límites

Esta propuesta es documentación. No sustituye el breaker Python, no modifica el gateway, no incorpora PyO3/maturin y no habilita tráfico Rust.
