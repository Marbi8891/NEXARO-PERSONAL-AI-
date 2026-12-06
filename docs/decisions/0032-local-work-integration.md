# ADR-0032: Temperatura, NEXARO Router, APEX (fase 1) y Learning Hub

- **Estado:** Aceptada
- **Fecha:** 2026-11-29

## Contexto

Había trabajo local sin subir, hecho sobre `main` (b5544cf) y no sobre la cadena de PRs #31-#37:
temperatura en el chat, un router de modelos por tarea, un planificador «APEX» y un Learning Hub.
Su `apply_patch.ps1` sustituía archivos enteros (habría borrado el trabajo de #32-#37), su
migración del Learning Hub usaba el número 14 (ya ocupado por `projects`) y `routers/chat.py`
pasaba `temperature=` a un servicio que en GitHub no lo acepta (error 500 en cada mensaje). Se
integra a mano sobre la cadena actual, sin aplicar el parche.

## Decisión

### Temperatura
- `CompletionRequest.temperature` (0-2, opcional). `ChatRequest.temperature` es **opcional y sin
  valor por defecto**: el trabajo local enviaba 0,7 siempre, lo que cambiaba el comportamiento de
  todos los clientes existentes. Sin temperatura, la del modelo.
- Solo la aplica Ollama (`options.temperature`). Bedrock y SageMaker la ignoran: sus rangos dependen
  del modelo (p. ej. 0-1). **VERIFY** antes de aplicarla en la nube.
- Interfaz: control en el panel del modelo, «Del modelo» por defecto; preferencia local por usuario.
- También en `/api/v1/chat`. Writing y Data Lab no la usan todavía.

### NEXARO Router
- En el gateway (`ai_gateway/router.py`), no en el router HTTP del chat: es selección de modelo y
  la podrán usar otras experiencias.
- Clasificación local por reglas (código, redacción, análisis, general), español e inglés. Sin
  modelo, sin red y sin registrar el texto.
- Elige **solo entre modelos instalados**. Sin modelo preferido instalado devuelve «ninguno» y el
  turno va por la cadena configurada **con sus respaldos** (el trabajo local fijaba el modelo por
  defecto como modelo elegido, lo que desactivaba los respaldos).
- `model: "router"` es un valor más del selector. La conversación guarda «router», no el modelo
  concreto: cada turno vuelve a elegir. **Revisado por [ADR-0047](0047-router-model-pinned-per-conversation.md)
  (2026-12-06): el modelo elegido en el primer turno se mantiene durante la conversación**, a su vez
  **sustituido por [ADR-0049](0049-router-topic-per-turn-with-switch-cost.md): cada turno vuelve a
  elegir por temática, valorando el coste de cambiar de modelo.** Precedencia sin cambios: modelo pedido > de la
  conversación > del agente/proyecto > automático.
- Preferencias por tarea: `NEXARO_ROUTER_MODEL_{CODING,WRITING,REASONING,GENERAL}` en `Settings`
  (no `os.getenv` en cada petición); se ignoran si el modelo no está instalado.
- Se informa con un evento SSE aditivo `routing` y un campo `routing` en `/api/chat`, solo cuando
  se usa. `GET /api/models` añade `router.available`.
- Coste: una consulta a `/api/tags` para elegir y otra del gateway para comprobar el modelo. En
  local son milisegundos; si importara, se cachearía la lista en el gateway.

### APEX, fase 1
- `products/reasoning/planner.py` y `POST /api/reasoning/plan`: plan determinista con pasos,
  criterios y verificación. Sin modelo, sin herramientas, sin persistencia, sin interfaz.
- Cambios sobre el trabajo local: textos y clasificación en español (antes solo reconocía inglés y
  todo caía en «general»); `GET /api/reasoning/status` ya no anuncia modos que no existen
  (`thinking`, `advanced-reasoning`); exige origen válido.
- Va en `products/` (es una funcionalidad), no en un paquete compartido nuevo.

### Learning Hub
- **El currículo vive en el código** (`products/learning/content.py`). El trabajo local lo copiaba
  a tablas con `INSERT OR IGNORE` al arrancar: una lección corregida en el código nunca se
  actualizaba en una base existente.
- Migración **19** `learning_progress` (SQLite y PostgreSQL): solo progreso y notas por usuario,
  con FK a `users` (antes sin FK) y `CHECK` de estado y longitud.
- Rutas con curso y lección (`/api/learning/courses/{c}/lessons/{l}[/progress]`); escritura con
  `validate_origin`; cuerpo validado con Pydantic (antes `dict`). Una consulta por petición.
- Vista `#/learning` con la estructura de Writing y entrada en Experiencias. «Preguntar al tutor»
  deja un borrador en el chat con el agente tutor; no se envía solo.

## Fuera de alcance

- Cambios de `compose.yaml` de la carpeta de pruebas (`nexaro-learning-test`): eran locales.
- `.gitignore` local: ya cubre `.env` y las bases de datos.

## Consecuencias

- **NEEDS_HUMAN:** una base que haya arrancado con el trabajo local tiene la migración 14 como
  `learning_hub`. Con esta rama, el arranque se detiene con «La migración 14 aplicada fue
  modificada» (no se corrompe nada, no arranca). No se migra automáticamente: hay que decidir
  qué hacer con esa base (ver el informe del PR).
- Existe una segunda clasificación por reglas (planificador) con categorías distintas a las del
  router. Unificarlas solo si se demuestra que conviene.
