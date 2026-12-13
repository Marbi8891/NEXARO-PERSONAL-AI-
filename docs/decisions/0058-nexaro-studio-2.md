# ADR-0058: NEXARO Studio 2.0, una sola capa visual y búsqueda global

- **Estado:** Propuesta (PR `feature/nexaro-studio-2.0`, pendiente de revisión del usuario).
- **Fecha:** 2026-12-13
- **Número:** 0058, comprobado libre el 13-12-2026 en `main` y en las PR abiertas (0056 es NEXARO IAM; 0057 lo usan tres PR abiertas: #153, #163 y #169).
- **Relacionado:** ADR-0026 (conversación primero), `docs/design-system.md`,
  `docs/design/STUDIO_2.0.md` (auditoría, capturas y pruebas).

## Contexto

El frontend acumulaba tres capas de estilos superpuestas («Enterprise UI refinement», «workspace
refresh» y NEXARO Studio) repartidas entre `layout.css`, `components.css` y `studio.css`. La
misma regla (botones, campos, tablas, barra lateral) estaba definida hasta tres veces y la última
ganaba por orden de carga. Eso producía errores reales:

- `[hidden]` no ocultaba botones con `display` propio (en Finanzas se veía «Cancelar edición» sin
  estar editando).
- En las páginas con pestañas, un hijo con `overflow` dentro de la columna flexible con altura fija
  se encogía hasta 0 y el panel siguiente tapaba las pestañas (Administración → Modelos no recibía
  el clic).
- No había forma de llegar a un módulo o a una conversación desde el teclado; los módulos
  secundarios estaban repartidos entre la barra lateral, el menú de cuenta y Experiencias.
- El backend ya enviaba métricas reales de cada respuesta (`done.metrics`) y el agente de cada
  mensaje, pero la interfaz no los mostraba.

## Opciones

| | Opción | Problema |
|---|---|---|
| A | Añadir una cuarta capa encima | Más reglas en conflicto; los errores de cascada siguen |
| **B** | **Fusionar las capas: una definición por regla, cada hoja con una función** | Cambio grande en CSS; exige verificar todas las vistas |
| C | Migrar a un framework o a utilidades (Tailwind) | Prohibido por el encargo y añade dependencias |

## Decisión

**B.** Mismos nombres de archivo (no cambia `index.html`, el service worker ni la CSP):

- `tokens.css`: única fuente de valores. Se añaden superficies (`--sunken`, `--border-strong`,
  `--surface-hover`), anillo de foco, escala tipográfica completa, capas (`--z-*`), duraciones y
  `--content-wide`.
- `base.css`: reinicio, accesibilidad y `[hidden] { display: none !important; }`.
- `layout.css`: acceso, barra lateral, cabecera y cuerpo de página.
- `components.css`: componentes y composición de las páginas de módulo, incluida la paleta.
- `studio.css`: conversación y módulos de trabajo.

Y tres funciones de interfaz que usan solo datos que ya existían:

1. **Paleta de comandos (Ctrl/Cmd + K)** con `<dialog>` nativo y patrón combobox/listbox. Lista
   acciones, las conversaciones ya cargadas por el historial y los módulos de
   `availableExperiences()` (los de administración, solo para administradores). Sin llamadas
   nuevas a la API.
2. **Metadatos de ejecución** bajo cada respuesta en vivo: modelo, tokens, tiempo total, velocidad
   y primera respuesta, solo los que el proveedor informa.
3. **Agente que responde** encima de la respuesta y **«Usar en el chat»** en la página de Agentes.

## Trade-offs

- Las PR abiertas que tocan `components.css`, `studio.css` o vistas (#139, #146, #149, #150, #152)
  tendrán conflictos de fusión. Se resuelven conservando sus selectores en la hoja que corresponde
  según esta ADR.
- `--content-max` pasa de 1440 px a 1200 px (ancho de lectura de los módulos); las vistas de
  trabajo a dos columnas usan `--content-wide`.
- Los metadatos de ejecución solo aparecen en respuestas generadas en la sesión: el backend no
  guarda las métricas por mensaje, y no se inventan al reabrir una conversación.

## Consecuencias

- No cambian contratos de API, autenticación, base de datos, PWA ni Docker.
- `tests/frontend/browser.mjs` añade escenarios de paleta, agentes y conversación con código en
  oscuro y móvil, con la cuenta `studio@x.io` del servidor de pruebas (el límite de mensajes por
  minuto es por usuario).
