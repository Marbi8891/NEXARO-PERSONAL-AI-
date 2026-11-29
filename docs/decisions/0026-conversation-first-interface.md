# ADR-0026: Interfaz centrada en la conversación

- **Estado:** Aceptada
- **Fecha:** 2026-11-29

## Contexto

El frontend del PR #31 seguía siendo un workspace de módulos: barra lateral con 12 entradas (Panel,
Finanzas, Seguridad, Administración...) y el chat como una vista más. El propietario pidió (brief
«Conversational UI redesign», 2026-11-29) que NEXARO sea una aplicación centrada en la conversación,
con la sencillez visual de los asistentes conversacionales y sin dashboard como pantalla principal,
manteniendo FastAPI + HTML/CSS/ES Modules, sin dependencias nuevas.

## Opciones

- **A. Mantener los módulos en la barra lateral** y rediseñar solo el chat: la navegación seguiría
  pareciendo un panel de administración.
- **B. Conversación primero** *(elegida)*: la barra lateral es conversación (nueva, búsqueda,
  historial por fechas, Agentes, Biblioteca) y la cuenta, abajo, reúne ajustes y módulos secundarios.

## Decisión

- `#/chat` es la pantalla principal (login, raíz y rutas desconocidas). El Panel pasa a «Actividad»
  en el menú de cuenta. Ninguna vista se elimina: Modelos, Documentos, Organizaciones, Finanzas,
  Desarrollador, Seguridad y Administración siguen en sus rutas y en el menú de cuenta.
- El historial vive en el marco (`components/history.js`): búsqueda en el navegador sobre la lista
  que ya devuelve `GET /api/conversations` (título y último mensaje) y grupos Hoy / Ayer / 7 días /
  30 días / Anteriores en la hora local.
- Cabecera del chat: título de la conversación, selector de modelo y menú (nueva, renombrar,
  eliminar). Composer: adjuntar y herramientas, agente y enviar/detener.
- Selectores de modelo y agente con botones de opción nativos en un panel (`components/popover.js`),
  no `<select>`: muestran proveedor, Local/Nube, tamaño y estado (modelo) o descripción y herramientas
  (agente). `GET /api/models` añade `cloud` (aditivo) para agrupar sin deducirlo del nombre.
- **Adjuntos:** el backend no tiene adjuntos por mensaje. «Adjuntar» guarda el archivo en los
  documentos de la organización elegida (mismas APIs y permisos que Documentos) y activa su consulta
  en el chat. La interfaz avisa de que lo ven los miembros de la organización.
- Markdown: tablas GFM y resaltado de sintaxis propio (`highlight.js`, sin dependencias, nodos DOM),
  con «Copiar» por bloque de código.

## Consecuencias

- Las fechas del servidor (UTC sin zona) se muestran en hora local (`dom.js`).
- **Proyectos** no existen en el backend; no se muestran en la interfaz hasta tenerlos (rama
  `feat/nexaro-ai-platform`). Se evita una entrada de navegación sin funcionalidad.
- Los tests E2E y de navegador usan los nuevos controles (`.send-button`, radios `chat-model` y
  `chat-agent`) y cubren pantalla inicial, selector de modelo, búsqueda, adjuntos y Markdown.
