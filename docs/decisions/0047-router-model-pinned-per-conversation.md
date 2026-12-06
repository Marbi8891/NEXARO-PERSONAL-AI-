# ADR-0047: Selección de modelo por temática en cada turno

- **Estado:** Sustituye la propuesta de fijación por conversación
- **Fecha:** 2026-12-06
- **Revisa:** ADR-0032 y la propuesta anterior de este ADR

## Decisión

Cuando el usuario selecciona Router, NEXARO clasifica el mensaje actual y selecciona de nuevo un modelo para cada turno, incluso dentro de una conversación existente. El historial se mantiene y se envía al modelo elegido para ese turno. No se fija el modelo en memoria ni en la base de datos.

La selección manual de un modelo tiene prioridad y no la modifica el router.

## Temáticas iniciales

- `cybersecurity`: ciberseguridad, pentesting, vulnerabilidades, malware, OSINT y herramientas de seguridad.
- `coding`: desarrollo, depuración, lenguajes, APIs y código.
- `data`: CSV, hojas de cálculo, pandas, análisis y visualización de datos.
- `science`: matemáticas y ciencias.
- `research`: investigación y búsqueda bibliográfica.
- `reasoning`: comparación, evaluación, planificación y estrategia.
- `writing`: redacción, resumen, traducción y corrección de textos.
- `general`: consultas sin una especialidad detectada.

La clasificación es local y determinista. No utiliza un LLM para decidir qué LLM llamar, no envía el mensaje a un servicio externo y no registra su contenido. Las reglas se ejecutan por orden de prioridad; ciberseguridad precede a términos técnicos generales.

## Selección del modelo

1. Si existe un override para la temática y está instalado, se usa.
2. En otro caso, se recorre la preferencia de familias de modelos para esa temática.
3. Solo se elige un modelo que el proveedor informe como instalado.
4. Si no hay candidato, se deja que el gateway use el modelo predeterminado y sus rutas de respaldo.
5. Los nombres de familias son preferencias, no garantía de calidad. La configuración puede sustituirlas y deben validarse con evaluaciones.

## Contexto y rendimiento

El historial de la conversación se mantiene en el servicio de conversaciones y se vuelve a enviar al modelo elegido. Como cada modelo puede tener su propia caché de prompt, un cambio de temática puede aumentar el tiempo hasta el primer token. Es un coste aceptado para priorizar la adecuación del modelo a cada pregunta. La ventana de historial existente y los límites del gateway siguen aplicándose.

## Rust y Python

Python sigue siendo la referencia funcional y aplica políticas, inventario de modelos y permisos. Rust conserva paridad con las reglas de clasificación y selección mediante el fixture compartido; no se activa como motor de producción por esta decisión.

## Seguridad y privacidad

- El router solo inspecciona el mensaje actual ya recibido por la aplicación.
- No envía prompts a un modelo clasificador ni a proveedores externos.
- No altera permisos de herramientas, guardias de seguridad, políticas del gateway o permisos cloud.
- Un modelo explícito elegido por el usuario no se sustituye automáticamente.

## Validación

Las pruebas cubren cambios de tema dentro de una misma conversación, selección manual, modelos ausentes, overrides, clasificación multilingüe y paridad Python/Rust.
