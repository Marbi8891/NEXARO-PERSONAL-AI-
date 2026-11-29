# ADR-0030: Almacenamiento común de archivos

- **Estado:** Aceptada
- **Fecha:** 2026-11-29
- **Revisa:** ADR-0028 (Data Lab: persistencia)

## Contexto

La auditoría de ADR-0029 encontró que NEXARO no tenía almacenamiento de archivos: los adjuntos se
convertían en documentos de texto de una organización y Data Lab no guardaba nada (ADR-0028). El
propietario decidió (2026-11-29) crear **un servicio común** para todo NEXARO, que compartan chat,
Workspace, Writing, Data Lab, Research, Conocimiento y agentes. Data Lab puede seguir procesando en
el navegador, pero la persistencia y la gestión de sus archivos pasan por el servicio común.

## Decisión

- **Un servicio, en el núcleo:** `packages/nexaro_core/files`. No conoce HTTP ni experiencias;
  cada experiencia lo usa por la API `/api/files` (o por el servicio, desde el backend).
- **Migración 17 (SQLite y PostgreSQL):**
  - `file_blobs(sha256, size_bytes, data)`: cada contenido se guarda **una vez**.
  - `files`: entrada del usuario (nombre, tipo, categoría `data`/`document`, tamaño, SHA-256,
    `source` = experiencia de origen, proyecto opcional con trigger de mismo propietario).
  - `documents.file_id` (nulo, `ON DELETE SET NULL`): de qué archivo sale un documento de
    Conocimiento.
- **Contenido en la base de datos**, no en una carpeta: las copias de seguridad existentes
  (`scripts/backup_nexaro.ps1` copia la base) y las transacciones lo cubren sin pasos nuevos, y
  funciona igual en PostgreSQL (`bytea`). Con 10 MB por archivo y 500 MB por usuario es razonable.
- **Propiedad:** cada archivo es de un usuario; lo ajeno es 404. Compartir con una organización es
  **copiarlo a Conocimiento** (`POST /api/organizations/{org}/documents/from-file/{file_id}`), con
  el permiso `documents:write` de siempre. El documento es una copia: borrar el archivo no lo borra.
- **Tipos admitidos** (lo que alguna experiencia sabe tratar): CSV, TSV, JSON, TXT, Markdown y PDF.
  Se comprueba el contenido (PDF empieza por `%PDF-`; el resto es UTF-8 sin bytes nulos), no solo la
  extensión. La descarga es siempre un adjunto con `nosniff` y una CSP `sandbox`.
- **Límites configurables:** `FILE_MAX_BYTES` (10 MiB; solo la subida de `/api/files` puede superar
  `MAX_BODY_BYTES`), `FILE_QUOTA_BYTES` (500 MiB por usuario, cuenta cada entrada aunque el contenido
  esté compartido, para no revelar si otro usuario tiene el mismo archivo) y 1000 archivos.
- **Auditoría** `file.upload` / `file.delete` sin nombres de archivo.

### Consumidores en esta versión

| Experiencia | Uso |
|---|---|
| Archivos (`#/files`) | Subir, filtrar por proyecto y tipo, mover, renombrar, descargar, borrar, abrir en Data Lab, añadir a Conocimiento |
| Data Lab | «Guardar en Archivos» (el estado actual, con la limpieza, como CSV) y «Abrir desde Archivos». El procesamiento sigue en el navegador |
| Writing | Exportar «A Archivos (.md)» en el proyecto del documento |
| Proyectos | Lista y sube los archivos del proyecto |
| Conocimiento | Copia el texto de un archivo propio (TXT, Markdown, CSV, JSON o PDF) |
| Chat | Adjuntos por mensaje (ver «Ampliación» abajo) |

## Ampliación: adjuntos del chat (2026-11-29)

El chat deja de convertir los adjuntos en documentos de una organización y usa este servicio:

- Sube a `/api/files` (`source=chat`, proyecto de la conversación) o elige archivos existentes.
- El mensaje envía `file_ids`; el servidor los resuelve con el usuario de la sesión (404 si alguno
  es ajeno o no existe) y extrae el texto con el mismo código que Conocimiento
  (`products/personal_ai/attachments.extract_text`).
- **Migración 18:** `message_files(message_id, position, file_id, included, sent_chars, note)`,
  solo referencias y hechos del mensaje; trigger de mismo dueño en SQLite y PostgreSQL.
- El contenido entra en el contexto del mensaje como datos no confiables delimitados
  (`<adjunto>`), con presupuesto `CHAT_ATTACHMENT_MAX_CHARS` y el límite de entrada del gateway.
- Detalle: [docs/architecture/chat-file-integration.md](../architecture/chat-file-integration.md).

## Revisión de ADR-0028

Se mantiene: el análisis se hace en el navegador y al modelo solo llega el resumen que el usuario
ve antes de enviarlo. Cambia: Data Lab ya no es «sin persistencia»; el usuario decide guardar en el
almacenamiento común y abrir desde él.

## Alternativas descartadas

- **Carpeta en el volumen** (`/data/files`): no la cubren las copias actuales ni las transacciones
  (archivos huérfanos si falla una escritura) y en PostgreSQL exigiría un volumen compartido.
  Se reconsiderará con un adaptador (disco u objeto) si los tamaños crecen; la interfaz del servicio
  no cambiaría.
- **Archivos por organización desde el inicio:** duplicaría Conocimiento, que ya es el espacio
  compartido de una organización.
- **Más tipos (imágenes, Office):** ninguna experiencia los trata todavía; se añaden con su consumidor.

## Consecuencias

- La base crece con los archivos: la copia de seguridad tarda más y ocupa más. Vigilarlo en el
  panel de operaciones (tamaño de la base).
- Research, agentes y Workspace aún no lo usan: siguientes integraciones
  (docs/architecture/ecosystem-integration.md §7). El chat lo usa desde la ampliación de arriba.
