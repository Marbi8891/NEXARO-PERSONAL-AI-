# NEXARO Studio 2.0: informe de entrega

Rama `feature/nexaro-studio-2.0`, creada desde `main` (4c25ce8). Decisión de arquitectura:
[ADR-0058](../decisions/0058-nexaro-studio-2.md). Sistema de diseño:
[design-system.md](../design-system.md).

## 1. Auditoría inicial del frontend

**Estructura real.** SPA en módulos ES sin build: `frontend/index.html`, enrutador por hash
(`js/router.js`), marco (`js/shell.js`), 24 vistas en `js/views/`, 14 componentes en
`js/components/`, 6 hojas de estilo. CSP estricta (`script-src 'self'`, sin estilos en línea),
PWA con service worker y manifiesto. Pruebas: `tests/unit/test_design_tokens.py` (contraste WCAG
AA en ambos temas y prohibición de colores fuera de `tokens.css`),
`tests/security/test_frontend_policy.py` (CSP, sin `innerHTML`), `tests/frontend/e2e.mjs`
(jsdom contra la API real con modelo falso) y `tests/frontend/browser.mjs` (Chromium real,
capturas y matriz de resoluciones).

**Línea base (antes de tocar nada):** 89 pruebas de diseño/CSP, 55 comprobaciones E2E y todos los
escenarios del navegador en verde.

**Limitaciones encontradas:**

| Área | Hallazgo | Impacto |
|---|---|---|
| CSS | Tres capas superpuestas («Enterprise UI refinement», «workspace refresh», Studio): botones, campos, tablas y barra lateral definidos hasta tres veces | Cambios impredecibles; 1.764 líneas |
| CSS | `.button { display: inline-flex }` anulaba `[hidden]` | «Cancelar edición» visible en Finanzas sin editar |
| CSS | Hijos con `overflow` (pestañas) se encogían a 0 en columnas flexibles con altura fija | El panel tapaba las pestañas de Administración |
| CSS | `td.actions { display: flex }` rompía la fila de la tabla | Bordes desalineados en la columna de acciones |
| Navegación | Sin búsqueda global ni atajos; módulos repartidos entre barra, menú de cuenta y Experiencias | Fricción para encontrar módulos y conversaciones |
| Conversación | El backend envía métricas reales (`done.metrics`) y el agente de cada mensaje; la interfaz no los mostraba | Poca visibilidad de la ejecución |
| Conversación | Saludo «¿En qué puedo ayudarte hoy?», contrario a las reglas del propio sistema de diseño | Inconsistencia de marca |
| Agentes | Monogramas «A», «A», «A»; sin forma de usar un agente desde su ficha | Identificación pobre, un paso extra |
| Code | Título duplicado, «DEVELOPMENT WORKSPACE» en mayúsculas e inglés y metadatos con «·» | Incumplía las reglas del sistema |
| PWA | `theme-color` y manifiesto con colores de la identidad anterior; `code-workbench.css` fuera del precacheo | Barra del navegador desentonada |

**PR abiertas con trabajo de frontend** (no se tocan; tendrán conflictos al fusionar): #139
(agent runtime UI), #146 (gestor de conversaciones), #149/#150 (IAM: MFA y passkeys), #152
(NEXARO CODE), #161 (recuperación de contraseña). Por eso la rama parte de `main` y no de ninguna
de ellas.

## 2. Decisiones de diseño

- **Evolución, no sustitución:** mismo blanco cálido/carbón cálido, lima solo para acción, foco e
  indicador; Inter; símbolo y wordmark sin cambios; conversación como pantalla principal.
- **Una definición por regla** (ADR-0058). 1.764 → 1.469 líneas de CSS, con más componentes.
- **Tokens nuevos** en `tokens.css`: `--sunken`, `--border-strong`, `--surface-hover`,
  `--focus-ring`, `--fs-base`, pesos y alturas de línea, `--space-7`, `--control-height-sm`,
  capas `--z-*`, `--duration-*`, `--content-wide`. `--content-max` = 1200 px para módulos.
- **Barra lateral:** «Nueva conversación» como única acción con borde, «Buscar» con su atajo,
  indicador lima en la sección activa; el campo del historial pasa a «Filtrar conversaciones».
- **Paleta de comandos (Ctrl/Cmd + K):** acciones, conversaciones y módulos disponibles,
  ordenados por coincidencia en el nombre antes que en la descripción. Solo datos ya cargados.
- **Respuesta del asistente:** agente que responde (si no es el general) y pie con copiar más
  modelo, tokens, tiempo total, velocidad y primera respuesta, solo los que el proveedor informa.
  La decisión de NEXARO Router sigue en su detalle desplegable.
- **Tablas:** cabecera hundida (`--sunken`), filas de 44 px, insignias de estado con punto.
- **Formularios:** foco con anillo de 3 px, selector de archivo nativo con aspecto de botón.
- **Agentes:** iconos por agente compartidos con el chat (`js/agent-meta.js`), permiso que exige
  cada herramienta y «Usar en el chat» (empieza una conversación nueva con ese agente).
- **Sin funciones ficticias:** no se ha añadido ningún módulo, métrica ni dato que el backend no
  proporcione.

## 2b. Segunda iteración: el resto de módulos

Revisión vista por vista (escritorio claro y oscuro, tablet y móvil, con datos reales del E2E) de
Documentos, Prompts, Finanzas, Desarrollador, Organizaciones, Seguridad, Administración, Ajustes,
Panel, Modelos, Experiencias, Capacidades, Archivos, Proyectos, Writing, Data Lab, Fábrica, Empleo,
Learning Hub y Code. Cambios:

| Patrón | Antes | Ahora | Módulos |
|---|---|---|---|
| Tabla de datos (`components/table.js`) | Tres cajas sueltas: buscador, tabla y paginador | Un marco: título y recuento, búsqueda y filtros en la cabecera, pie dentro; sin paginador si hay una página; sin buscador si no hay filas | Todos los que listan datos |
| Tablas en móvil | Desplazamiento horizontal | Cada fila es una ficha (etiqueta de columna + valor, `data-label`) | Ídem |
| Acciones en filas | Botones lima en cada fila | Secundarias; el lima queda para la acción de la página | Prompts, Agentes, Archivos... |
| Tabla dentro de tarjeta | Marco y título repetidos | La tarjeta pone el título; la tabla no repite marco | Organizaciones, Agentes |
| Selector de organización y periodo | Tarjeta a todo el ancho | Una línea compacta bajo el encabezado | Documentos, Prompts, Finanzas, Desarrollador, Seguridad |
| Campos `label.field > span` | Etiqueta de 18 px sin estilo | Etiqueta como el resto de formularios | Fábrica, Empleo, Learning |
| «Nuevo...» de las listas laterales | Lima, junto a otro botón lima en el estado vacío | Acción de lista con borde | Writing, Fábrica, Empleo |
| Acciones del asistente de Writing | Texto sin affordance | Chips con borde | Writing |
| Ajustes | Filas de rejilla estiradas: huecos de cientos de píxeles con ventanas altas | `align-content: start` | Ajustes |
| Seguridad | Columna «Fecha (UTC)» con hora local | «Fecha» | Seguridad |
| Panel y Seguridad | Leyenda del gráfico pegada a las cifras | Separación | Panel, Seguridad |
| Code en móvil | Dos estados vacíos de 72 vh | Altura según contenido | Code |
| CSS | `.form-row`, `.form-actions` y `.link-button` repetidos en `studio.css` anulaban la regla móvil | Una sola definición | Proyectos y formularios de dos columnas |

Pruebas añadidas: 1 comprobación E2E (tabla de datos) y 2 escenarios del navegador (tablas como
fichas en 390 px; Ajustes sin huecos y `[hidden]` en Finanzas). `tests/frontend/shots.mjs` acepta
`FULL=1` (ventana alta) y `ALL=1` (todas las vistas en cualquier tema o tamaño).

## 2c. Tercera iteración: Control Center y NEXARO IAM

Mientras se revisaba la PR se fusionaron en `main` el Control Center (ADR-0052) y NEXARO IAM
(ADR-0056). La rama incorpora `main` (merge, sin reescribir historia) y lleva Studio 2.0 a esas
pantallas:

| Pantalla | Cambio |
|---|---|
| Control Center: navegación interna | Mismo indicador de sección activa que la barra lateral (fondo suave + barra lima), sin texto de color; en móvil, pestañas con subrayado |
| Control Center: barra de cada sección | «Actualización automática» en una línea compacta junto a «Actualizar» |
| Estado global y servicios | Sin franjas laterales de color: punto + texto; el borde solo se marca en aviso o fallo (la insignia ya dice el estado) |
| Tablas con fechas | Columnas de fecha y hora sin partir en tres líneas (`className: "nowrap"`) en Control Center, Administración, Seguridad, Documentos, Agentes y Desarrollador |
| Recuento de tablas | No se repite si el título ya lleva una cifra («200 registros») |
| Alta del segundo factor | Tras activar, el encabezado pasa a «Verificación en dos pasos activada» y desaparece la alternativa de passkey; códigos en una línea cada uno (tarjeta de 480 px), Copiar y Descargar uno junto a otro |
| Paleta de comandos | Llega a cada sección del Control Center (solo administradores) y a «Seguridad de la cuenta». Las secciones viven en `js/control-sections.js`, fuente única para la navegación del Control Center y la paleta |

Notas: la ADR de Studio pasa a ser la **0058** (la 0056 es NEXARO IAM y la 0057 la reclaman tres PR abiertas). `studio@x.io` es ahora el
administrador con MFA de la batería del navegador; los escenarios de Studio usan `ui@x.io`.
`tests/frontend/shots.mjs` da de alta el TOTP del administrador y captura también el alta, los
códigos, la verificación y la recuperación de contraseña.

## 3. Archivos

| Archivo | Cambio |
|---|---|
| `frontend/css/tokens.css` | Tokens nuevos; misma paleta y pares de contraste |
| `frontend/css/base.css` | `[hidden]` siempre oculta; tokens de tipografía y capas |
| `frontend/css/layout.css` | Reescrito: acceso, barra lateral, cabecera, cuerpo, cajón móvil |
| `frontend/css/components.css` | Reescrito: componentes únicos, paleta, composición de módulos |
| `frontend/css/studio.css` | Conversación y módulos de trabajo sin duplicados |
| `frontend/css/code-workbench.css` | Tokens en lugar de valores sueltos |
| `frontend/js/components/command-palette.js` | **Nuevo:** paleta de comandos |
| `frontend/js/agent-meta.js` | **Nuevo:** iconos y permisos de herramientas compartidos |
| `frontend/js/shell.js` | Búsqueda en barra y cabecera, fuentes de la paleta |
| `frontend/js/components/history.js` | Expone las conversaciones cargadas; «Filtrar conversaciones» |
| `frontend/js/views/chat.js` | Agente que responde, pie con metadatos, saludo sobrio |
| `frontend/js/views/agents.js` | Iconos, permisos, «Usar en el chat», estado como insignia |
| `frontend/js/views/code.js` | Una línea de contexto y estado, sin título duplicado |
| `frontend/index.html`, `manifest.webmanifest`, `sw.js` | Colores de la identidad actual; caché v17 con `code-workbench.css` |
| `tests/frontend/e2e.mjs` | +3 comprobaciones: pie de respuesta, paleta, «Usar en el chat» |
| `tests/frontend/browser.mjs` | +4 escenarios: paleta, agentes, conversación en oscuro y móvil |
| `tests/frontend/server.py` | Cuenta `studio@x.io` para los escenarios nuevos |
| `tests/frontend/shots.mjs` | **Nuevo:** capturas rápidas de todas las vistas (herramienta de desarrollo) |
| `docs/…` | ADR-0058, este informe, sistema de diseño y capturas |

## 4. Capturas

En `docs/design/screenshots/` (las genera `BROWSER=1 tests/frontend/run.sh`): espacio de trabajo
(`d-light-chat*.png`, `d-dark-chat-code.png`), barra contraída (`d-dark-collapsed.png`),
conversación con código (`d-light-chat-code.png`, `m-dark-chat-code.png`), router
(`d-dark-model-picker.png`), agentes (`d-light-agents.png`), paleta (`d-light-palette.png`),
documentos, administración, seguridad, tema claro y oscuro y móvil (`m-*.png`, `t-dark-admin-768.png`).

## 5. Resultado de las pruebas

| Suite | Resultado |
|---|---|
| `tests/unit/test_design_tokens.py` + `tests/security/test_frontend_policy.py` | 89 OK |
| `pytest tests/unit tests/security tests/integration` (con `main` incorporado) | 1.644 OK, 24 omitidas (Docker, Ollama real, Terraform y copia real no disponibles en este entorno) |
| `tests/frontend/e2e.mjs` (jsdom contra la API real) | 72 OK (incluye las de IAM y Control Center de `main`) |
| `tests/frontend/browser.mjs` (Chromium real) | 43 escenarios OK, sin errores de consola, sin desbordamiento horizontal en 1920, 1440, 1366, 768, 390 y 360 px |
| Smoke de Docker | No ejecutado: no hay Docker en el entorno de trabajo |

## 6. Problemas conocidos

- Las métricas de ejecución no se guardan por mensaje en el servidor: al reabrir una conversación
  el pie solo ofrece copiar. Guardarlas exigiría un cambio de base de datos, fuera de alcance.
- Los iconos PNG de la PWA siguen sin regenerarse a partir de `symbol.svg` (ya lo anotaba
  `test_design_tokens.py`).
- `docs/design-system.md` describe el símbolo como campo azul marino; la interfaz lo muestra sobre
  una baldosa lima desde Studio 1. No se ha cambiado el activo de marca.
- En el selector de archivo nativo, el texto del botón («Seleccionar archivo») lo pone el
  navegador según su idioma.
- Conflictos previsibles con las PR #139, #146, #149, #150 y #152 (ver ADR-0058).

## 7. Despliegue

No hay migraciones ni variables nuevas. En la máquina de despliegue:

```bash
git fetch origin && git checkout feature/nexaro-studio-2.0   # o main, una vez fusionada
docker compose build backend && docker compose up -d
```

El service worker pasa a la caché `nexaro-shell-v17` y los estáticos se sirven con
`Cache-Control: no-cache`: una recarga basta para ver la versión nueva.

## 8. Siguientes pasos recomendados

1. Revisar y fusionar esta PR antes de #146 y #152 para que resuelvan sus conflictos sobre la
   estructura nueva.
2. Guardar `done.metrics` por mensaje (columna JSON en `messages`, ADR aparte) para mostrar los
   metadatos también al reabrir.
3. Regenerar los PNG de la PWA desde `symbol.svg`.
4. Llevar al patrón de página de módulo las vistas de trabajo (Writing, Fábrica, Empleo) cuando se
   rediseñen sus flujos.
