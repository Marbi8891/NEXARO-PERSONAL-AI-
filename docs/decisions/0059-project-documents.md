# ADR-0059: Documentos de proyecto (NEXARO Workspaces, fase 3)

- **Estado:** Propuesta (PR draft pendiente de revisión)
- **Fecha:** 2026-12-13
- **Rama:** `feature/nexaro-capabilities-3.0`
- **Relacionado:** ADR-0027 (proyectos), ADR-0012 / ADR-0058 (búsqueda en documentos),
  ADR-0030 (archivos), `docs/capabilities-3.0/README.md` (P3)

## Contexto

Un proyecto (ADR-0027) puede apuntar a una organización de documentos, pero el chat del proyecto
busca en **todos** los documentos de esa organización. Si hay varios proyectos sobre la misma
organización (por ejemplo, el espacio «Personal»), unos contaminan a otros. La petición 3.0 pide
documentos por proyecto sin romper el aislamiento ni las reglas de propiedad de la organización.

## Opciones

| | Opción | Ventaja | Problema |
|---|---|---|---|
| **A** | **`documents.project_id`: el documento sigue siendo de la organización del proyecto** | Reutiliza permisos, aislamiento, límites, índices BM25 y vectoriales, auditoría y API; una migración pequeña | Los ven los miembros de la organización con `documents:read`: no son privados |
| B | Tablas propias de documentos privados del proyecto | Privados de verdad | Duplica fragmentado, índices, límites y API; `documents.organization_id` es NOT NULL y rehacer la tabla en SQLite es una migración arriesgada |
| C | Enlazar archivos del almacenamiento común al proyecto y buscar en ellos | Sin documentos nuevos | Los archivos no están fragmentados ni indexados: habría que repetir toda la búsqueda |

## Decisión

**A.**

- **Migración 27** (SQLite y PostgreSQL):
  - `documents.project_id` (nulo, `ON DELETE SET NULL`) con índice parcial.
  - Triggers: solo el propietario del proyecto, solo en la organización de documentos del
    proyecto, y el proyecto de un documento no se cambia después.
  - La inmutabilidad hace que los índices en memoria, que se invalidan por altas y bajas
    (ADR-0058), nunca queden desfasados.
- **API**
  - `project_id` opcional al crear un documento: JSON, PDF y desde archivo.
  - Proyecto ajeno, inexistente o de otra organización: el mismo 404.
  - `GET …/documents?project_id=` filtra.
  - `GET /api/projects/{id}` incluye `documents`: `null` si el usuario ya no puede leer la
    organización.
- **Chat**
  - Si la conversación es de un proyecto con documentos activos en la organización consultada,
    ambas vías de búsqueda (BM25 y semántica) se limitan a ellos.
  - Sin documentos de proyecto, se busca en toda la organización, como antes.
  - Las estadísticas BM25 (idf, longitud media) siguen siendo las de la organización: filtrar
    no cambia la puntuación de un fragmento, solo cuáles se devuelven.
- **Borrar el proyecto:** los documentos quedan en la organización sin proyecto, igual que las
  conversaciones.
- **Interfaz:** tarjeta «Conocimiento del proyecto» y botón «Añadir al conocimiento» en cada
  archivo del proyecto. Reutiliza `from-file`, sin subir dos veces. La tarjeta avisa de quién ve
  los documentos.

**ASSUMPTION:** «documentos del proyecto» significa conocimiento acotado al proyecto, no privado.
Con un solo usuario (el uso actual) da igual. **NEEDS_HUMAN:** si se quieren documentos de
proyecto que otros miembros de la organización no vean, hace falta B.

## Trade-offs y consecuencias

- `+` Acaba con la contaminación entre proyectos que comparten organización, sin duplicar el
  subsistema de documentos.
- `+` Las reglas de la organización no cambian: aislamiento y permisos idénticos.
- `−` No son privados frente a otros miembros de la organización (lo dice la interfaz).
- `−` Para pasar un documento a otro proyecto hay que borrarlo y volver a añadirlo (decisión de
  inmutabilidad).
- `−` La actividad del proyecto (historial desde `audit_events`) queda para P3.1: no hacía falta
  para acotar el conocimiento.

## Verificación

- `tests/integration/test_project_documents.py` (8). Cubre subida, listado, filtro y detalle; el
  404 indistinguible (ajeno, otra organización, inexistente); que el chat busca solo en el
  proyecto, también en turnos siguientes; la vuelta a toda la organización; la vía semántica
  acotada; que borrar el proyecto conserva los documentos; el detalle sin acceso a la
  organización; y las reglas en la base de datos sin pasar por la API.
- **Pruebas de mutación:** si se desactiva el acotado en el servicio, en BM25 o en la vía
  semántica, los tests fallan (2, 1 y 1).
- E2E: un archivo del proyecto pasa a su conocimiento y el detalle lo lista.
- `test_upgrade_paths.py`: actualización desde todas las versiones hasta la 27.
- **VERIFY:** `test_postgres_schema.py` (DDL de PostgreSQL escrito, no ejecutado aquí).
