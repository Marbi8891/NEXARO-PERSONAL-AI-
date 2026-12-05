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
- `state -> Literal["closed", "open", "half_open"]`
- `failures -> int`

El adaptador debe obtener el tiempo monotónico en el límite Python y pasarlo al núcleo Rust. El crate no debe leer reloj de pared ni depender de un runtime async.

Cada operación Rust debe ser breve y síncrona. Si el objeto puede compartirse entre hilos, proteger las transiciones con un mutex dentro del adaptador. Adquirir y liberar el bloqueo dentro de cada método; nunca conservarlo durante `await`, streaming o llamadas al proveedor. Los getters deben ser observacionales y no consumir la sonda.

## Bloqueador de paridad que debe resolverse

El código Python actual implementa la sonda asignando `_opened_at = clock()` en `allow()`. El Rust actual mantiene `probe_in_flight` y bloquea explícitamente una segunda sonda.

Con cooldown positivo, ambos bloquean normalmente una segunda llamada mientras transcurre el cooldown. Con cooldown cero, difieren: Python puede admitir otra llamada inmediatamente porque el estado vuelve a ser `half_open`; Rust consume una sola sonda. La prueba Rust específica de cooldown cero documenta esa diferencia.

No conectar el adaptador hasta tomar una decisión explícita:

1. Igualar Rust al comportamiento Python actual, incluyendo cooldown cero; o
2. Cambiar el contrato de ambos lenguajes en una PR separada, con pruebas compartidas y aceptación explícita del cambio de comportamiento.

La opción 1 minimiza el riesgo de migración. No se debe resolver silenciosamente durante la integración.

## Estrategia de integración gradual

1. Mantener `ai_gateway.breaker.CircuitBreaker` como implementación por defecto.
2. Añadir el adaptador como módulo opcional, importado de forma segura. Si la extensión no está instalada o falla su carga, usar Python.
3. Inyectar la fábrica del breaker en `Gateway` para pruebas; conservar Python como valor por defecto.
4. Ejecutar la misma fixture compartida contra Python y Rust para transiciones, umbrales, cooldown, fallo de sonda, éxito, lectura de estado y cooldown cero.
5. Añadir pruebas de concurrencia: muchas llamadas simultáneas a `allow()` tras el cooldown deben admitir como máximo una sonda cuando esa sea la semántica aprobada.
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
