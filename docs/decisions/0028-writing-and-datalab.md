# ADR-0028: Writing y Data Lab

- **Estado:** Aceptada; la persistencia de Data Lab la **revisa ADR-0030**
- **Fecha:** 2026-11-29

## Contexto

ADR-0027 dejó Writing y Data Lab como las dos experiencias pendientes sin bloqueos: solo necesitan el
modelo local. El propietario autorizó continuar («Adelante», 2026-11-29) en una rama nueva apilada sobre
el PR #32. Reglas del encargo que condicionan el diseño: nada de datos simulados, el contenido generado
por el modelo es no confiable y no se destruyen datos del usuario.

## Decisión

### Writing

- Migración 15 (SQLite y PostgreSQL): `writing_documents` (propietario, proyecto opcional con
  `ON DELETE SET NULL`, título, tipo, contenido ≤ 200 000 caracteres) y `writing_versions`
  (`UNIQUE(document_id, version)`, `ON DELETE CASCADE`). Triggers en ambos motores: un documento solo
  entra en un proyecto **del mismo propietario**.
- Tipos: documento, correo, informe, artículo, currículum, carta de presentación y propuesta.
- Versiones: se guarda una al crear y otra en cada cambio de título o contenido (no al cambiar solo tipo
  o proyecto). Máximo 50: se descartan las más antiguas. **Restaurar crea una versión nueva**; nunca
  reescribe el historial.
- API: `GET/POST /api/writing` (`?project_id=` opcional), `GET/PATCH/DELETE /api/writing/{id}`,
  `GET /api/writing/{id}/versions`, `POST /api/writing/{id}/versions/{n}/restore`,
  `POST /api/writing/{id}/assist`. Un documento ajeno es 404.
- Asistente: mejorar, corregir, resumir, acortar, ampliar, continuar, cambiar tono e instrucción libre
  (≤ 500 caracteres, pasa por el filtro de temas restringidos). Trabaja sobre la selección o el
  documento (≤ 24 000 caracteres), que viaja como datos dentro de `<texto>` sin poder cerrar el
  delimitador. **Devuelve una propuesta y no guarda nada**: el usuario la compara, la aplica o la
  descarta, y aplicar es una edición más que se guarda al pulsar Guardar (o Ctrl+S, o al salir de la
  vista con cambios).
- Exportación a `.md` y `.txt` en el navegador (Blob). Vista previa Markdown con el renderizador seguro
  del chat.

### Data Lab

> **Revisión (ADR-0030, 2026-11-29):** el procesamiento sigue en el navegador, pero el usuario puede
> «Guardar en Archivos» (almacenamiento común) y «Abrir desde Archivos». Lo que sigue describe el
> diseño original; donde dice que no se guarda, rige ADR-0030.

- El archivo (CSV, TSV o JSON; ≤ 10 MB, ≤ 100 000 filas, ≤ 200 columnas) se procesa **en el navegador**
  (`frontend/js/dataset.js`): no se sube ni se guarda, y se pierde al recargar. Parser CSV RFC 4180 con
  detección de separador; números en formato internacional y español («1.234,50»).
- En el cliente: tipos por columna, estadísticas (vacíos, distintos, mín/media/mediana/máx o valores más
  frecuentes), búsqueda y filtro por columna, limpieza (espacios, filas vacías, duplicados, quitar
  columna) con deshacer, gráfico de una columna (histograma de 10 tramos o 10 valores más frecuentes) y
  exportación CSV/JSON de lo filtrado.
- Preguntar a la IA: `POST /api/datalab/analyze` recibe **solo el resumen** (esquema, estadísticas y las
  10 primeras filas). La interfaz enseña ese JSON exacto antes de enviarlo y el test comprueba que lo
  enviado es lo enseñado. El servidor lo acota (60 columnas, 20 filas, 120 caracteres por celda) y lo
  pasa como datos dentro de `<datos>`. Las reglas piden decir si las cifras salen de las estadísticas
  (todo el conjunto) o de la muestra.

### Común

- `nexaro_api/assist.py::complete_once`: llamada única al modelo con el mismo guardián de temas, la
  concesión de generación y el gateway del chat (errores 422/502 iguales). Writing usa el agente
  `productivity` y Data Lab el agente `data`.
- La respuesta del modelo se pinta como texto (propuestas) o con el Markdown seguro (análisis): nunca
  como HTML.

## Alternativas descartadas

- **Subir el archivo de Data Lab al servidor**: permitiría análisis sobre todas las filas, pero obliga a
  almacenar datos del usuario, cuotas y borrado. Se pospone hasta que haya un caso real.
- **Autoguardado continuo en Writing**: generaría una versión por pulsación o exigiría versionado por
  tiempo. Se guarda de forma explícita y al salir de la vista.
- **Editor enriquecido (contenteditable)**: más superficie de XSS y más código; Markdown en un
  `textarea` cubre los tipos de documento pedidos.

## Consecuencias

- El análisis de Data Lab solo ve un resumen: preguntas que necesitan todas las filas (p. ej. una suma
  por grupo) pueden quedar sin respuesta exacta y el modelo debe decirlo. Las estadísticas por columna sí
  son de todo el conjunto.
- Exportar a `.docx` o PDF queda fuera: el navegador puede imprimir la vista previa.
- Prompt Studio y Model Arena siguen siendo las siguientes experiencias sin bloqueos externos.
