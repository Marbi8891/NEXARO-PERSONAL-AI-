# Arquitectura híbrida Rust + Python para NEXARO AI

**Estado:** dirección objetivo, integración incremental  
**Documento de referencia:** arquitectura híbrida Rust + Python  
**Base de referencia auditada:** `main` en el SHA `fa6c6959d75a4473feecdb87c3f06e862aa347ec` (2026-12-17)

## 1. Decisión

NEXARO AI seguirá siendo una única aplicación. Python y Rust colaborarán dentro de la misma arquitectura y cada componente tendrá una responsabilidad definida.

- **Python será el plano de control y orquestación:** FastAPI, API pública, agentes, workflows, permisos, políticas de negocio, integración de proveedores, gestión de modelos y coordinación de tareas.
- **Rust será el plano de ejecución especializado:** operaciones deterministas o intensivas donde las pruebas demuestren ventajas de rendimiento, concurrencia, seguridad de memoria o consumo.
- **Ollama y los proveedores externos** seguirán gestionando la inferencia. NEXARO coordina las llamadas y aplica sus políticas.
- **El frontend actual** seguirá usando HTML, CSS y ES Modules. No necesita migrarse por esta decisión.

No se migrará un módulo a Rust por el lenguaje en sí. La complejidad operativa y el coste de mantenimiento deben justificar cada integración.

## 2. Estado real de la base

En el SHA de referencia auditado, `main` contiene:

- Workspace Cargo con `nexaro-contracts`, `nexaro-router` y `nexaro-breaker`.
- Contratos Rust con DTOs compatibles con los esquemas del gateway Python y fixtures JSON compartidos.
- Implementación Rust del clasificador/router determinista y del Circuit Breaker.
- Binding opcional PyO3 para el Circuit Breaker en `bindings/python-breaker`.
- Adaptador Python `packages/ai_gateway/rust_breaker.py`, con fallback a Python.
- Router funcional Python en `packages/ai_gateway/router.py`.

La paridad del Circuit Breaker Python/Rust está integrada en `main` y dispone de un workflow específico de CI. Su selección sigue siendo explícita: Python conserva el valor predeterminado. El crate Rust `nexaro-router` y sus contratos/fixtures existen, pero la decisión del router en producción sigue siendo Python; no se debe describir el router Rust como activo en producción.

La aplicación principal mantiene FastAPI/Python. SQLite sigue siendo el motor de persistencia utilizado por la aplicación. Esta propuesta no implica cambiar base de datos, despliegue ni API pública.

## 3. Límites entre capas

| Área | Responsable principal | Uso de la otra capa |
|---|---|---|
| API, autenticación y sesiones | Python | Rust solo si un componente aislado lo justifica |
| Agentes y workflows | Python | Invocar módulos Rust mediante contratos |
| Políticas y permisos | Python | Rust puede ejecutar validaciones puras duplicables con pruebas de paridad |
| Proveedores e inferencia | Python | Rust puede preparar datos o procesar resultados si hay beneficio medido |
| AI Router | Python coordina | Rust puede clasificar o puntuar candidatos como función especializada |
| Circuit Breaker | Python mantiene la interfaz y el fallback | Rust puede ejecutar la máquina de estados |
| Procesamiento intensivo | Según medición | Rust cuando supere la alternativa Python en pruebas representativas |
| Persistencia y migraciones | Python inicialmente | No duplicar escrituras ni migrar la base de datos en esta fase |
| Auditoría y observabilidad | Python coordina | Rust emite resultados estructurados bajo el mismo contrato |
| Frontend | HTML/CSS/ES Modules | Sin cambio |

La autorización, el aislamiento de usuarios y las decisiones con efectos secundarios se mantienen en el backend Python. Un módulo Rust no sustituye estas comprobaciones.

## 4. Comunicación entre Python y Rust

Se utilizará el mecanismo más sencillo que corresponda al ciclo de vida del componente:

1. **PyO3** para funciones locales, síncronas y de alta frecuencia. Debe limitarse el tiempo dentro del GIL y no mantener locks durante operaciones de red o esperas asíncronas.
2. **HTTP/JSON interno** si el componente necesita ejecutarse como proceso independiente o tener un ciclo de vida separado.
3. **gRPC/Protobuf** solo cuando existan varios servicios independientes y un contrato estable que justifique esa complejidad.

No se crearán microservicios ni se añadirán Redis, NATS, colas o bases de datos adicionales por anticipación.

## 5. Contratos compartidos

Los mensajes entre lenguajes deben usar DTOs versionados y explícitos. No se compartirán estructuras internas de implementación.

Cada contrato debe definir:
- versión y campos obligatorios/opcionales;
- tipos, límites y valores permitidos;
- resultado y códigos de error;
- timeout y reglas de cancelación;
- comportamiento ante campos desconocidos;
- datos que nunca pueden aparecer en logs, como secretos, cookies o credenciales.

Los fixtures JSON compartidos serán la referencia de compatibilidad. Python y Rust deben ejecutar los mismos casos y producir resultados equivalentes, salvo diferencias documentadas y aprobadas.

## 6. Fallback y activación

- Python continúa siendo la implementación predeterminada.
- La extensión Rust será opcional y su ausencia no impedirá arrancar NEXARO.
- Los errores de importación o carga de la extensión podrán activar fallback a Python antes de crear estado operativo.
- No se ocultarán errores durante una operación Rust ya iniciada si cambiar a Python pudiera perder estado o alterar decisiones.
- Las banderas para probar Rust estarán desactivadas por defecto y se habilitarán explícitamente en tests, benchmarks o entornos controlados.
- No se cambiará el comportamiento del gateway ni el tráfico de producción sin una PR revisada y autorización explícita.

## 7. Secuencia de trabajo

### Fase 0 — Baseline y contratos
Inventariar las rutas reales, contratos, consumidores, dependencias, errores y métricas. Ejecutar CI completa y registrar fallos preexistentes por separado.

### Fase 1 — Fundaciones compartidas (integrada en main)
El workspace Cargo, los DTOs y los fixtures compartidos están en `main`. Mantener la CI Rust y las pruebas de compatibilidad como requisito de cada cambio.

### Fase 2 — Adaptador optativo del Circuit Breaker (integrado en main)
El adaptador PyO3 y la paridad del Circuit Breaker están integrados. Python sigue siendo el valor predeterminado y Rust se selecciona mediante inyección explícita.

### Fase 2b — Router Rust (pendiente de integración de producción)
Mantener el router Python como referencia. Cualquier binding o activación Rust debe demostrar paridad con los fixtures, fallback, concurrencia, errores y mejora medida antes de cambiar el comportamiento.

### Fase 3 — Integración en el plano Python
Inyectar fábricas o funciones Rust detrás de interfaces Python. Mantener el control de políticas, permisos, proveedores, agentes y workflows en Python.

### Fase 4 — Validación
Ejecutar pruebas de paridad, concurrencia, cancelación, timeout, errores, carga y pruebas extremo a extremo. Comparar CPU, memoria y latencia en el mismo hardware y con la misma carga.

### Fase 5 — Activación controlada
Proponer Rust como opción en un entorno de prueba solo cuando supere los criterios de aceptación. Mantener un rollback inmediato a Python. La activación general requiere aprobación expresa.

## 8. Criterios de aceptación por componente

- Paridad funcional contra fixtures compartidos.
- Pruebas de límites, entradas inválidas y errores.
- Pruebas concurrentes y de cancelación cuando correspondan.
- Fallback Python probado con extensión ausente o incompatible.
- Sin cambios no aprobados en API, autenticación, permisos, datos o despliegue.
- Benchmark reproducible y representativo, sin cifras inventadas.
- Observabilidad con identificadores de correlación y redacción de datos sensibles.
- CI verde en los workflows afectados.
- Procedimiento de rollback probado y documentado.

## 9. Riesgos y límites

- No convertir NEXARO en dos aplicaciones independientes.
- No reescribir FastAPI ni trasladar agentes y políticas a Rust como objetivo automático.
- No duplicar reglas de autorización en ambas capas.
- No mantener dos implementaciones divergentes sin fixtures y pruebas de paridad.
- No cambiar lenguaje y base de datos en una misma fase.
- No asumir que Rust elimina vulnerabilidades de lógica, autorización, SSRF o prompt injection.
- No activar Rust por defecto basándose solo en un microbenchmark secuencial.

**Regla de proyecto:** Python conserva la coordinación y el control. Rust se incorpora como motor especializado detrás de interfaces estables. Cada integración debe poder probarse, medirse y revertirse sin interrumpir NEXARO.
