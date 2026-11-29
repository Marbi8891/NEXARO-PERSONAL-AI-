# ADR-0029: Integración del ecosistema sobre los servicios existentes

- **Estado:** Aceptada
- **Fecha:** 2026-11-29

## Contexto

El encargo «NEXARO — Ecosystem Integration & Unified Platform» (2026-11-29) pide que todas las
experiencias usen los mismos servicios (motor de IA, agentes, contexto, proyectos, archivos,
conocimiento, herramientas, permisos y observabilidad), sin duplicados, y que cada integración tenga
código, API, persistencia y tests. Exige auditar antes de escribir código.

La auditoría ([integration-inventory.md](../architecture/integration-inventory.md)) encontró que
los servicios centrales ya son únicos: un gateway, una autenticación, un historial y un perfil de
agente común. Los huecos reales eran de **conexión** y de **observabilidad**, no de servicios
duplicados:

1. El registro de uso no decía desde qué experiencia, con qué agente ni en qué proyecto se llamó al
   modelo: el administrador no podía diagnosticar por experiencia.
2. Writing y Data Lab ignoraban el proyecto: un documento asignado a un proyecto no recibía sus
   instrucciones, su agente ni su modelo.
3. La página del proyecto solo mostraba conversaciones.
4. Lo escrito en Writing no podía pasar a Conocimiento.

## Decisión

- **Atribución de uso** (migración 16, SQLite y PostgreSQL): `model_usage.experience`, `agent` y
  `project_id`, nulos en filas anteriores. Viajan en `CompletionRequest` (los proveedores los
  ignoran) y el gateway los guarda sin el contenido. Valores: `chat`, `api` (claves de API),
  `writing`, `datalab`, `knowledge`. `GET /api/admin/usage` añade `by_experience` (aditivo) y
  Administración lo muestra. Sin clave foránea a `projects`: es un registro histórico.
- **Contexto de proyecto común:** `project_context()` y `preferred_agent()` en
  `nexaro_api/assist.py`; `complete_once()` pasa el proyecto a `build_system_prompt`, el mismo
  ensamblador que usa el chat. Writing lo toma del proyecto del documento; Data Lab acepta
  `project_id` opcional (404 si es ajeno). Precedencia del modelo: el de la petición, el del
  proyecto, automático. Agente: el **integrado** preferido del proyecto o el de la experiencia.
- **Proyecto como punto de unión en la interfaz:** la página del proyecto lista sus documentos de
  Writing y crea documentos dentro.
- **Writing → Conocimiento** con el endpoint de documentos existente (`documents:write`), sin API
  nueva: mismo índice, mismos permisos, misma auditoría.

## Alternativas descartadas

- **Un «Context Engine» nuevo** que sustituya a `build_system_prompt`, el historial y `docs.search`:
  hoy no hay dos implementaciones que unificar. Crear la capa sin un segundo consumidor real sería
  una abstracción sin uso. Se formaliza cuando lleguen memoria y herramientas.
- **Un almacenamiento de archivos nuevo** para cumplir «Data Lab → File storage»: cambia
  ADR-0028 (datos solo en el navegador) y exige decidir dónde viven los archivos, cuotas, retención
  y borrado. Es una decisión de alto impacto: queda como **NEEDS_HUMAN**.
- **Borrar las tablas sin uso** de la migración 2: no se destruye esquema sin aprobación expresa.

## Consecuencias

- El administrador ve peticiones, errores, tokens y latencia por experiencia y agente. Las filas
  anteriores aparecen como «sin atribuir».
- Un proyecto aporta el mismo contexto en chat, Writing y Data Lab.
- Siguen pendientes (ver ecosystem-integration.md §7): almacenamiento de archivos, conocimiento
  por usuario/proyecto, Obsidian en la interfaz, registro de herramientas, memoria, política de
  privacidad por tarea y los agentes personales en Writing y Data Lab.
