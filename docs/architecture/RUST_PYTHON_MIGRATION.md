# Arquitectura híbrida Rust + Python

**Estado:** propuesta de arquitectura para NEXARO AI 1.0  
**Rama:** `architecture/rust-python-hybrid`  
**Base auditada:** `main`  
**Alcance:** evolución incremental del monolito modular existente; no autoriza una reescritura ni cambios destructivos.

## 1. Decisión

NEXARO utilizará ambos lenguajes según su ventaja técnica:

- **Rust** para el plano de control, servicios de backend, concurrencia, seguridad de memoria, validación, coordinación de agentes, acceso a datos y componentes de infraestructura.
- **Python** para capacidades especializadas de ML/IA cuando el ecosistema de bibliotecas, los bindings o la velocidad de experimentación aporten una ventaja concreta.
- **Ollama y los proveedores de modelos** seguirán siendo motores de inferencia externos. NEXARO no duplicará el runtime de los modelos sin una necesidad medida.

No se establece una cuota de código por lenguaje. El objetivo es reducir complejidad total, mejorar seguridad y mantener capacidad de evolución.

## 2. Estado actual observado en `main`

La auditoría inicial de los archivos principales confirma:

- Backend: Python 3.12, FastAPI y Uvicorn.
- Arquitectura: monolito modular con límites explícitos entre `apps/api`, `packages/*` y `products/*`.
- Frontend: HTML, CSS y ES Modules, servido por la API; no requiere migración por el cambio de backend.
- Persistencia: SQLite es el motor usado por la aplicación. Hay DDL para PostgreSQL y pruebas de paridad, pero la aplicación aún no ejecuta sobre PostgreSQL.
- IA: `ai_gateway` integra Ollama, Bedrock y SageMaker; el producto Personal AI consume el gateway.
- Despliegue: Compose ejecuta un backend y conecta Ollama externo o el perfil Ollama incluido. El backend usa volumen persistente, filesystem de solo lectura y restricciones de capacidades.
- Calidad: pytest, Ruff, Mypy, cobertura, pruebas de seguridad, integración y frontend.
- No se ha encontrado una implementación Rust ni un workspace Cargo en la rama `main` durante esta auditoría.

Referencias internas: `README.md`, `ARCHITECTURE.md`, `DEVELOPMENT.md`, `pyproject.toml`, `requirements/base.txt`, `compose.yaml`, `Makefile` y `apps/api/nexaro_api/main.py`.

La rama `main` no se ha modificado. Esta auditoría no equivale a verificar el estado real de todos los servicios.

### Baseline CI observado

La ejecución de CI de la PR documental (#101) completó Ruff, formato, Mypy, seguridad, frontend y Terraform. La fase pytest terminó con **1.157 tests pasados, 10 omitidos y 1 fallido**, con cobertura total del **93,39 %** (umbral configurado: 80 %). El fallo es `tests/unit/test_ai_error_diagnostics.py::test_system_prompt_says_links_are_not_opened`: la prueba exige el literal `no puedes abrirlo`, mientras que `products/personal_ai/prompts.py` expresa actualmente la regla como «no afirmes que lo has abierto». Es una discrepancia preexistente entre prueba y prompt, no un fallo introducido por la documentación de migración. Debe resolverse por separado antes de exigir CI verde como baseline.

## 3. Reparto de responsabilidades

| Dominio | Lenguaje preferente | Criterio |
|---|---|---|
| API pública y middleware | Rust, por etapas | Axum/Tower; conservar contratos HTTP |
| Identidad, sesiones y autorización | Rust, por etapas | Tipos explícitos, límites y pruebas de seguridad |
| AI Gateway / routing | Rust para políticas y coordinación | Python solo para adaptadores ML especializados |
| Agent orchestration | Rust | Estado, permisos, límites, cancelación y trazabilidad |
| Ejecución de herramientas | Rust | Allowlist, aislamiento y broker; nunca confiar en el prompt |
| Persistencia y repositorios | Rust | SQLx; migración compatible y transaccional |
| Auditoría y observabilidad | Rust | Eventos estructurados, redacción y correlación |
| Memoria y recuperación | Mixto | API y almacenamiento en Rust; modelos/experimentos en Python si conviene |
| Embeddings / reranking | Python o proveedor externo | Decidir por benchmark y soporte del modelo |
| Entrenamiento / fine-tuning / evaluación ML | Python | Ecosistema PyTorch y Hugging Face |
| Frontend | Mantener actual | No depende del lenguaje del backend |
| Scripts operativos existentes | Mantener hasta sustituirlos | No reescribir scripts estables sin beneficio |

## 4. Topología objetivo

Inicialmente se mantiene un **monolito modular** y se extraen servicios solo cuando exista una razón operativa. Rust no implica microservicios automáticamente.

- `nexaro-api`: API Axum, autenticación, middleware y composición de módulos.
- Crates internos: dominio, contratos, políticas, repositorios, agentes, auditoría y observabilidad.
- `nexaro-ml-runtime`: servicio Python opcional para tareas que requieran librerías ML específicas.
- Ollama/proveedores: procesos externos de inferencia.
- PostgreSQL/SQLite: motores de persistencia soportados según la fase y los requisitos de despliegue.

La comunicación entre procesos se decide por caso:
- HTTP/JSON para una primera integración simple y depurable.
- gRPC/Protobuf cuando haya servicios independientes, contratos estables y beneficio demostrado.
- PyO3 solo para funciones locales de alta frecuencia donde el coste de serialización/red sea relevante y la gestión del ciclo de vida sea segura.

No se introducirá gRPC, Redis, NATS, Qdrant ni otro servicio solo por anticipación. Cada dependencia nueva debe justificar coste operativo y funcionalidad.

## 5. Contratos y compatibilidad

Antes de sustituir un módulo:

1. Documentar entradas, salidas, errores, códigos HTTP, eventos SSE y reglas de autorización.
2. Crear pruebas de contrato a partir del comportamiento actual.
3. Definir esquemas versionados para mensajes entre Rust y Python.
4. Mantener compatibilidad del frontend y clientes existentes.
5. Evitar compartir estructuras internas; intercambiar DTOs explícitos.
6. No pasar secretos, cookies ni credenciales de proveedor en logs o mensajes de diagnóstico.

La API pública se mantiene compatible durante la migración salvo que se apruebe expresamente una versión nueva.

## 6. Estrategia de datos

- No cambiar SQLite y el lenguaje del backend en el mismo paso.
- Mantener las migraciones versionadas y comprobar checksums, rollback y copias de seguridad.
- Crear repositorios Rust que respeten el esquema y las invariantes actuales.
- Probar SQLite primero, porque es el motor utilizado en el despliegue actual.
- Validar PostgreSQL en una fase separada antes de declararlo soportado en producción.
- No realizar migraciones automáticas destructivas ni eliminar columnas/tablas durante la coexistencia.
- La migración de datos debe ser repetible, verificable y con procedimiento de recuperación.

## 7. Secuencia de migración

### Fase 0 — Baseline y contratos
- Congelar una referencia de `main` y registrar SHA.
- Ejecutar CI completa y pruebas locales disponibles.
- Inventariar módulos, dependencias, endpoints, tareas, migraciones y dependencias circulares.
- Medir latencia, memoria y throughput de las rutas críticas.
- Definir contratos y pruebas de caracterización.

**Salida:** informe de baseline reproducible. No se cambia el runtime de producción.

### Fase 1 — Workspace y fundación Rust
- Crear workspace Cargo con MSRV explícita.
- Configurar fmt, Clippy, tests, auditoría de dependencias y CI.
- Crear crates pequeños: `nexaro-contracts`, `nexaro-config`, `nexaro-observability`.
- Añadir health check interno y pruebas.
- Mantener el despliegue Python intacto.

**Salida:** Rust compilable y probado en CI, sin alterar el servicio actual.

### Fase 2 — Primer servicio vertical
- Seleccionar un componente acotado y con bajo acoplamiento tras completar el inventario.
- Ejecutar Rust en paralelo o detrás de una bandera de configuración.
- Comparar resultados con la implementación Python.
- Hacer shadow testing sin duplicar efectos secundarios.
- Habilitar canary solo tras pasar contratos, seguridad y rendimiento.

**Salida:** primer módulo Rust utilizado de forma controlada y reversible.

### Fase 3 — Plano de control
Migrar progresivamente coordinación de tareas, políticas del router, auditoría y servicios de dominio. Cada módulo requiere pruebas de equivalencia y rollback.

### Fase 4 — API y persistencia
Migrar endpoints por grupos funcionales a Axum y repositorios SQLx. Conservar rutas, cookies, CSRF, cabeceras, límites, SSE y códigos de error.

### Fase 5 — Reducción de Python
Retirar solo módulos cuya paridad esté demostrada. Mantener Python para ML especializado, experimentación y dependencias sin alternativa equivalente.

### Fase 6 — Optimización
Comparar resultados medidos, coste de despliegue, consumo, complejidad operativa y calidad de respuestas. No se considerará éxito el porcentaje de Rust por sí solo.

## 8. Criterios de aceptación por módulo

- Equivalencia funcional demostrada mediante pruebas.
- Contratos HTTP/eventos sin regresiones no aprobadas.
- Autenticación, autorización, tenant isolation y límites conservados.
- Pruebas de errores, cancelación, timeouts y concurrencia.
- Sin secretos en logs; trazas con redacción.
- Migraciones de datos verificadas y recuperación documentada.
- CI verde en Linux y Windows cuando el componente afecte a ambos.
- Benchmark comparable con la versión anterior.
- Plan de rollback probado.
- Documentación actualizada.

## 9. Riesgos que deben evitarse

- Reescribir todo el backend antes de tener pruebas de caracterización.
- Convertir el monolito modular en microservicios sin necesidad.
- Migrar simultáneamente lenguaje, base de datos, autenticación y despliegue.
- Duplicar lógica de autorización entre Rust y Python.
- Permitir que los agentes ejecuten comandos por el mero hecho de estar escritos en Rust.
- Suponer que Rust elimina vulnerabilidades de lógica, autorización, SSRF, prompt injection o configuración.
- Mantener dos implementaciones activas indefinidamente sin una fecha de retirada.
- Añadir dependencias de infraestructura que no se utilicen.

## 10. Primer entregable de implementación

La primera implementación no debe sustituir FastAPI. Debe añadir el workspace Rust, sus verificaciones CI y contratos compartidos mínimos. Después de medir y revisar el inventario, se elegirá el primer módulo vertical para migrar.

**Regla de proyecto:** cada PR migra una responsabilidad, incluye pruebas de equivalencia, declara qué queda en Python y explica cómo revertir el cambio.
