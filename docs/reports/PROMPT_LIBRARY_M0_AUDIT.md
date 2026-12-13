# Auditoría M0 — NEXARO Prompt Library 2.0

- **Fecha:** 2026-12-13
- **Repositorio:** `Marbi8891/NEXARO-PERSONAL-AI-`
- **Rama auditada:** `main`
- **Commit base:** `49c413e61a4d5db01bad2ba3a6dd2866108a254a`
- **Alcance:** inspección estática de backend, API, persistencia, permisos, frontend, agentes, ejecución y pruebas.
- **Cambios de producto:** ninguno. Esta auditoría no ejecuta migraciones ni modifica código.

## 1. Resultado ejecutivo

La biblioteca de prompts de ADR-0025 está integrada en el monolito y tiene una base funcional que conviene conservar. Ya resuelve el ciclo individual de creación, edición, versionado, restauración, instalación desde catálogo y preparación de un mensaje para el chat normal.

No existe, en el código inspeccionado, un motor de workflows que coordine varios agentes o prompts. Los agentes actuales son perfiles de una petición de chat. El ejecutor de APEX procesa operaciones tipadas de Python en un workspace aislado; no es un orquestador de modelos. El planificador de APEX genera planes deterministas, pero no los ejecuta.

Por tanto, el diseño inicial de ADR-0053 debe corregirse: reutilizar perfiles, permisos, guardias, gateway, auditoría y componentes de interfaz, pero construir un coordinador secuencial acotado para los workflows. No debe afirmarse que ya existe una orquestación reutilizable.

**Recomendación:** conservar la biblioteca actual, iniciar M1 con packs y catálogo, y separar M2 (definición/versionado) de M3 (ejecución). Antes de ejecutar workflows habrá que diseñar un punto de generación compartido que no evite las protecciones del chat.

## 2. Inventario de la implementación actual

### Biblioteca y catálogo

| Área | Código actual | Estado observado |
|---|---|---|
| Servicio de dominio | `products/personal_ai/prompt_library.py` | CRUD, validación, renderizado, versiones y catálogo |
| API | `apps/api/nexaro_api/routers/prompts.py` | CRUD, instalación, historial, restauración y render |
| Esquemas HTTP | `apps/api/nexaro_api/schemas.py` | Modelos Pydantic para crear, actualizar, instalar y renderizar |
| Catálogo | `products/personal_ai/catalogue/prompts.json` | 100 prompts versionados en el repositorio como datos estáticos |
| Frontend | `frontend/js/views/prompts.js` | Lista, editor, historial, catálogo y «Usar en el chat» |
| Cliente API | `frontend/js/api.js` | Métodos para todos los endpoints actuales |

La validación del dominio limita los nombres de variables a identificadores, admite los tipos `text` y `textarea`, limita etiquetas y variables y comprueba que las variables usadas en la plantilla estén declaradas. Los valores se sustituyen como texto literal; no se vuelven a interpretar como nuevas plantillas.

El catálogo es de solo lectura y vive en el código. La instalación copia un prompt a la organización y es idempotente mediante `catalogue_id`. No hay entidades de pack, manifiestos de packs, importación/exportación ni instalación agrupada.

El frontend construye el contenido con la utilidad `h()`; el encabezado del archivo declara expresamente que no usa `innerHTML`. La interfaz permite editar el prompt y conservar las variables ya declaradas, pero no expone todos los campos de definición de variables que admite la API (por ejemplo, tipo, obligatoriedad y valor por defecto) como un editor completo.

### Persistencia y migraciones

La migración 0012 crea:

- `prompts`, vinculada a `organizations`, con identificador de catálogo y versión actual.
- `prompt_versions`, con snapshots por versión y clave foránea compuesta para mantener el vínculo con la organización.

La restauración lee un snapshot anterior y crea una versión nueva; no rebobina el número de versión. El borrado del prompt elimina su historial mediante la cascada definida en el esquema.

La última migración presente en ambas carpetas es la **0024**:

- `packages/nexaro_core/database/migrations/sqlite/0024_control_center.sql`
- `packages/nexaro_core/database/migrations/postgresql/0024_control_center.sql`

La siguiente migración de plataforma, si M1/M2 requieren tablas nuevas, será la **0025**. Para SQLite hay que registrar la migración en `packages/nexaro_core/database/migrations.py`, dentro de `platform_migrations()`, porque el runner comprueba que la secuencia sea continua. También hay que crear el SQL equivalente en ambas carpetas.

**Nota sobre PostgreSQL:** el adaptador `Database` que usa la aplicación inspeccionada abre conexiones con `sqlite3`; el arranque `apps/api/nexaro_api/bootstrap.py` utiliza el runner SQLite. El repositorio mantiene DDL PostgreSQL paralelo y `tests/integration/test_postgres_schema.py` lo aplica a un servidor de prueba para comprobar paridad de tablas/columnas, permisos y RLS. Esa prueba no demuestra por sí sola que la API tenga un adaptador PostgreSQL operativo. No se debe declarar soporte PostgreSQL en ejecución hasta verificar esa capa por separado.

### Permisos, aislamiento y auditoría

- `prompts:read`: propietario, administrador, miembro y lector.
- `prompts:write`: propietario, administrador y miembro.
- Los endpoints de organización aplican `require_permission`; las mutaciones comprueban `Origin` y abren una transacción de escritura.
- Las consultas del servicio incluyen `organization_id`; las claves foráneas compuestas y las políticas RLS están presentes en el DDL PostgreSQL de las tablas de prompts.
- Los eventos registran acciones como crear, instalar, actualizar, restaurar y borrar. El helper de auditoría no guarda el contenido del prompt.
- El endpoint de render requiere lectura y devuelve un mensaje preparado. No llama al proveedor; el usuario lo revisa y lo envía por `POST /api/chat`.

La matriz de roles y el aislamiento están cubiertos por pruebas de integración.

## 3. Qué existe realmente para agentes y ejecución

### Agentes como perfiles

- `products/personal_ai/agents.py` declara perfiles predefinidos, sus reglas, herramientas permitidas y límites de salida.
- `products/personal_ai/custom_agents.py` gestiona agentes personales.
- `products/personal_ai/org_agents.py` gestiona agentes de organización y comprueba membresía, estado y permiso `agents:run`.
- `apps/api/nexaro_api/routers/chat.py` resuelve un único perfil por petición y llama a `PersonalAIService.chat()`.
- `products/personal_ai/service.py` procesa un turno: prepara historial, contexto, adjuntos, prompt de sistema, selección de modelo y llamada al proveedor. No coordina una lista de etapas.

El sistema actual aporta piezas reutilizables para un workflow: resolución de perfiles, instrucciones subordinadas al prompt general, permisos de herramientas y aislamiento por organización. No aporta un ejecutor de pasos LLM.

### Runtime y planificador

- `products/agent_runtime/operations.py` acepta operaciones tipadas `python.run` y `python.unittest`. El servidor construye el argv y no admite comandos arbitrarios.
- `apps/api/nexaro_api/routers/agent_executions.py` comprueba workspace, consume una aprobación de un solo uso y envía la operación al ejecutor aislado.
- `products/reasoning/planner.py` produce planes deterministas con pasos y criterios; su propia documentación indica que no llama a modelos, no ejecuta herramientas y no persiste resultados.

Ninguno de esos módulos debe reutilizarse como motor de workflows LLM.

### Tablas heredadas

La migración 0002 creó `agents`, `agent_runs` y `tasks`. `agent_runs` está ligado mediante clave foránea a un único `agent_id`; su estado representa una ejecución de agente genérica, no una definición versionada de workflow con pasos y prompts distintos. ADR-0022 ya documentaba que esas tablas no eran el runtime de los agentes especializados. No conviene reutilizarlas como modelo completo de workflows sin un diseño explícito.

## 4. Pruebas existentes y huecos

La suite `tests/integration/test_prompt_library.py` ya cubre:

- Creación, normalización, actualización y snapshots de versiones.
- Restauración como nueva versión.
- Rechazo de variables inválidas, etiquetas excesivas y plantillas mal formadas.
- Búsqueda, filtros y borrado.
- Renderizado y envío al chat normal.
- Límite de longitud del mensaje renderizado.
- Instalación idempotente desde el catálogo.
- Validez y estabilidad de los 100 identificadores del catálogo.
- Aislamiento entre organizaciones, matriz de roles y comprobación de origen.

`tests/integration/test_org_agents.py` y `tests/integration/test_agents.py` cubren permisos, perfiles, aislamiento y uso de agentes en el chat. `tests/integration/test_postgres_schema.py` valida el DDL PostgreSQL y su paridad con SQLite.

No se encontraron pruebas ni endpoints para packs, workflows secuenciales, ejecución de varios pasos, importación/exportación, constructor de prompts ni datasets de evaluación. Esta revisión fue estática; no se ejecutó CI ni la suite local.

## 5. Matriz de reutilización

| Capacidad requerida | Reutilizar | Construir o ampliar |
|---|---|---|
| Packs | catálogo JSON, validación de prompts, instalación idempotente, permisos y auditoría | manifiesto de pack versionado, asociación de prompts, exportación/importación y resolución de conflictos |
| Editor de prompts | servicio de dominio, esquemas, componentes de formulario y vista actual | edición completa de metadatos de variables y UX de packs |
| Workflow Builder | perfiles, permisos, validación de prompts, API de organizaciones y componentes frontend | modelo de workflow, validación de grafo lineal y editor de pasos |
| Ejecución de workflow | AI Gateway, controles de prompt, resolución de modelo, métricas y auditoría, una vez expuestos por una interfaz de aplicación compartida | coordinador secuencial, estados de ejecución, paso a paso, límites y cancelación entre etapas |
| Prompt Builder | catálogo, renderizado y borrador de chat | flujo de generación/revisión/prueba y guardado explícito como prompt o versión |
| Evaluación | AI Gateway, catálogo de modelos, métricas de uso y auditoría | datasets, casos, criterios deterministas, evaluador opcional con IA y comparador de resultados |

## 6. Diseño técnico recomendado tras M0

### M1 — Prompt Packs

1. Definir un manifiesto de pack versionado con identificador estable, versión semántica, metadatos y snapshots portables de los prompts incluidos.
2. Agrupar inicialmente entradas del catálogo actual en packs oficiales sin duplicar el contenido de cada prompt en otra base de datos.
3. Implementar instalación idempotente por organización y una política explícita para conflictos: conservar, duplicar o actualizar. Nunca sobrescribir en silencio.
4. Validar estrictamente el manifiesto importado, el tamaño total, el número de prompts, variables, longitudes e identificadores.
5. Separar packs oficiales del catálogo de packs creados por organizaciones. Decidir la persistencia de los packs propios antes de escribir la migración.
6. Añadir pruebas de importación malformada, repetición de instalación, conflicto de versión y aislamiento entre organizaciones.

### M2 — Definición y edición de workflows

1. Crear un modelo propio de workflow con versiones inmutables.
2. Primera versión lineal: lista ordenada de pasos, sin ciclos, paralelismo, triggers externos ni herramientas autónomas.
3. Cada paso declara perfil/prompt, entradas autorizadas, variables y salidas permitidas.
4. Validar que las referencias entre pasos solo apunten a pasos anteriores y a salidas declaradas.
5. M2 guarda y valida definiciones; no ejecuta modelos todavía.

### M3 — Ejecución

Antes de implementar el runner, extraer o diseñar una interfaz de aplicación compartida para generar una etapa sin crear conversaciones de usuario artificiales ni saltarse las protecciones del chat. Debe conservar:

- Inspección de entrada y salida y política de contenido.
- AI Gateway, selección de modelo, fallback permitido y métricas de uso.
- Límites de longitud, timeout, concurrencia y presupuesto.
- Resolución del perfil y comprobación de permisos en cada ejecución.
- Auditoría con datos mínimos y sin guardar secretos.
- Cancelación cooperativa entre pasos; no prometer cancelar una operación que el ejecutor no puede interrumpir.

La ejecución debe guardar la versión exacta del workflow y del prompt usada, además del estado de cada paso. Los resultados de pasos se pasan mediante un contrato explícito, no compartiendo el historial completo automáticamente.

### M4 y M5

- Prompt Builder: generar un borrador, mostrarlo, permitir probarlo y requerir confirmación para crear un prompt nuevo o una versión nueva.
- Evaluation Engine: empezar con criterios deterministas; identificar por separado cualquier evaluación hecha por otro modelo. Guardar modelo/configuración disponibles, dataset, versión evaluada y resultado por caso. No promover automáticamente resultados a producción.

## 7. Decisiones y riesgos que deben resolverse antes de implementar

1. **Propiedad de packs:** si un pack puede ser personal, de organización o ambos; quién puede publicar y actualizar packs compartidos.
2. **Portabilidad:** confirmar que los exports contienen snapshots de prompts y no solo IDs internos de otra organización.
3. **Conflictos:** política de actualización cuando la organización haya modificado un prompt instalado desde un pack.
4. **Workflow runner:** definir el contrato de generación compartido con el chat para no duplicar ni omitir controles.
5. **Retención:** cuánto tiempo conservar entradas y salidas de ejecuciones y evaluaciones, y qué contenido se excluye de auditoría.
6. **PostgreSQL:** verificar el alcance real de soporte runtime antes de comprometer una migración de aplicación en ambos motores.
7. **Concurrencia de versiones:** la API actual no recibe una versión esperada al actualizar un prompt. Al ampliar el editor o habilitar escrituras concurrentes, valorar control optimista para evitar actualizaciones perdidas.

## 8. Criterio de salida de M0

M0 queda técnicamente documentado con esta auditoría. La conclusión que modifica el plan inicial es que el runner secuencial debe construirse: no existe actualmente un motor de orquestación de agentes que pueda reutilizarse.

No se han creado tablas, endpoints, pantallas ni funcionalidades nuevas. El siguiente paso de implementación es M1, empezando por cerrar el contrato de manifiesto y la política de propiedad/versionado de packs. M2 puede diseñarse en paralelo, pero su ejecución queda separada para M3.
