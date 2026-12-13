# ADR-0057: Importación de colecciones ZIP en Archivos

- **Estado:** Propuesta para revisión
- **Fecha:** 2026-12-13

## Contexto

El almacenamiento común (ADR-0030) admite CSV, TSV, JSON, TXT, Markdown y PDF, con un máximo
configurable de 10 MiB por archivo y una cuota de 500 MiB por usuario. El límite global de cuerpo
HTTP es de 2 MiB. Una colección de estudio puede contener decenas o cientos de documentos y no
resulta práctico subirlos uno a uno.

## Decisión propuesta

Añadir `POST /api/files/import-zip` como ruta de importación, sin almacenar el ZIP como archivo
y sin cambiar el esquema de base de datos. Cada miembro compatible se registra en el servicio
existente `nexaro_core.files`, por lo que mantiene propiedad, deduplicación, cuota, permisos y
auditoría del almacenamiento común.

La importación conserva el contexto de carpetas en el nombre visible, separado por « — », porque
el modelo actual de archivos no tiene una columna de ruta o carpeta. Se procesan recursivamente
archivos ZIP internos hasta dos niveles. Se omiten formatos no admitidos, metadatos de macOS,
rutas inseguras y archivos individuales vacíos o superiores al límite por archivo.

## Límites de seguridad

- ZIP de entrada: 100 MiB.
- Contenido declarado descomprimido acumulado: 200 MiB.
- Máximo: 500 entradas considerando ZIP internos.
- Profundidad máxima de ZIP internos: 2.
- Cada archivo importado sigue sujeto a `FILE_MAX_BYTES` y a la cuota individual `FILE_QUOTA_BYTES`.
- Rechazo de ZIP cifrados, dañados y rutas con traversal; no se extrae ningún archivo al sistema
  de archivos del servidor.
- La ruta tiene un override específico en `BodyLimitMiddleware`; las demás rutas conservan
  `MAX_BODY_BYTES`.

Los archivos se guardan en una única transacción. Si se agota la cuota o falla el almacenamiento,
la operación se revierte completa. Los archivos con contenido inválido se omiten y se contabilizan.

## Consecuencias y límites conocidos

- El contenido ZIP no se conserva como archivo descargable; se guardan sus miembros admitidos.
- La jerarquía se representa en el nombre, no como carpetas navegables.
- La extracción y escritura usan memoria del proceso, acotada por los límites anteriores.
- Conocimiento sigue siendo una acción posterior: el usuario puede seleccionar cada archivo
  compatible y copiar su texto a una organización con permiso `documents:write`.
- No se cambia `MAX_BODY_BYTES`, el esquema de datos ni el funcionamiento de la subida individual.
