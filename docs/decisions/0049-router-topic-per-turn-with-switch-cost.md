# ADR-0049: Router por temática en cada turno, con coste de cambio

- **Estado:** Propuesta (PR #129, pendiente de revisión y de prueba en el equipo de despliegue)
- **Fecha:** 2026-12-06
- **Sustituye:** [ADR-0047](0047-router-model-pinned-per-conversation.md) (modelo fijado por conversación y su revisión B1)
- **Revisa:** [ADR-0032](0032-local-work-integration.md) (NEXARO Router)
- **Relacionado:** ADR-0048 (PR #128, respaldo entre proveedores, solo documental)

## Contexto

El propietario aprobó como política funcional el **cambio inteligente de modelo según la temática de cada mensaje**: con «Según la tarea», cada turno se clasifica y se elige modelo, también dentro de una conversación, conservando el historial. La elección manual del usuario tiene prioridad.

Las mediciones en el equipo de despliegue (i7-8565U, CPU, Ollama) cuantifican el coste de cambiar de modelo. Los datos son de ADR-0047 y del benchmark aislado de la PR #125:

- **Caché por modelo.** Cada modelo tiene su propia caché de prompt. Un cambio obliga a releer todo el historial a unos 23 tokens/s y, si el modelo no está cargado, a cargarlo (5–13 s).
- **Benchmark de 14 turnos.** Medido desde el turno 6. Cambiando de modelo en cada turno: p50 de 35,5 s y p95 de 98,3 s hasta la primera palabra. Con el modelo fijado: 3,2 s y 21,1 s.
- **Prueba real con modelo fijado.** `qwen2.5-coder:3b` respondió mal a lo que no era código: bucles y explicaciones incorrectas.

La PR #129, en su primera versión, cambiaba en cada turno con un clasificador de expresiones regulares por orden de prioridad. Tenía falsos positivos medidos, sin confianza ni tareas mixtas:

- «inyección de dependencias» → ciberseguridad.
- «función» matemática → programación.
- «email sobre el bug» → programación.

Además asignaba preferencias de calidad entre modelos generalistas sin ninguna medición.

## Opciones (DECISION REVIEW del 2026-12-06)

| | Opción | Ventaja | Coste |
|---|---|---|---|
| A | Cambiar en cada turno solo por temática | Cumple la política al pie de la letra | ~35 s de p50 hasta la primera palabra en cada cambio; beneficio entre generalistas sin demostrar |
| B | Mantener ADR-0047 + B1 | La más rápida | No cumple la política aprobada |
| **C** | **Decidir en cada turno puntuando también el coste del cambio** | Cambia cuando la temática lo pide (código ↔ general); entre modelos igual de aptos no pierde la caché | Un peso más, configurable |

## Decisión

**C**, elegida por el propietario el 2026-12-06.

### 1. Clasificación (`ai_gateway.router.classify`)

- **Reglas compartidas.** Las señales están en `packages/ai_gateway/router_rules.json`, un único archivo que leen Python y Rust.
- **Pesos.** Peso 3 para un término inequívoco del tema y peso 1 para uno que también aparece en otros temas. Cada término distinto suma una vez, sin distinguir mayúsculas. El texto se pasa a minúsculas Unicode completas en los dos lenguajes.
- **Confianza.** `(ganadora / total) × min(1, ganadora / 3)`.
  - Por debajo del umbral (0,5, configurable) el mensaje es **ambiguo**: la temática es `general` y la probable queda como `guess`, que cuenta a medias en la puntuación.
  - Así, un «¿y si fuera con una tupla?» en una conversación de código mantiene el modelo de código, y «explícame la inflación» no.
- **Tarea mixta.** Hay segunda temática cuando su puntuación es al menos 2 y al menos la mitad de la ganadora. Cuenta un 30 % en la idoneidad.
- **Sin LLM clasificador.** Llamar a un modelo para elegir modelo costaría, en este hardware, segundos por turno y desalojaría la caché del modelo que responde. El análisis semántico o con LLM queda fuera hasta que una evaluación demuestre que mejora la elección lo bastante para pagar ese coste.

### 2. Inventario (`ai_gateway.model_catalog`)

- **Declarado** (catálogo por familia en `router_rules.json`, con la fuente: la ficha del fabricante):
  - especialidades por temática (`specialist`, `capable`, `limited`);
  - si es multimodal;
  - si genera traza de razonamiento;
  - ventana de contexto.
  - Una familia no declarada se trata como generalista `capable` y se marca «no declarada».
- **Medido:**
  - instalado (lista del proveedor);
  - cargado (`/api/ps`);
  - parámetros y contexto reales (`/api/tags`, `/api/show`, con caché de 10 min);
  - velocidad observada (tabla `model_usage`, 7 días, caché de 60 s);
  - en pausa por fallos (cortacircuitos por modelo);
  - calidad por temática **solo** si se aporta un archivo de benchmark interno (`NEXARO_ROUTER_QUALITY_FILE`). Sin él, la calidad es neutra (0,5) para todos: no se inventa.

### 3. Selección (`rank`, `route`)

Puntuación = Σ peso × componente, con pesos por defecto: idoneidad 1,0 · calidad 0,5 · latencia 0,2 · memoria 0,05 · coste 0,1 · **cambio 0,2**.

- **Latencia.** Mitad «está cargado» y mitad velocidad observada relativa.
- **Memoria.** `1 - parámetros/límite`.
- **Coste.** 1 para modelos locales.
- **Cambio.** 1 si es el modelo que respondió el turno anterior de esa conversación.

Se descartan, con el motivo visible en la interfaz:

- los no disponibles;
- los de traza de razonamiento larga (`deepseek-r1`);
- los de más de 8 B parámetros (configurable);
- los que no tienen contexto suficiente.

Los dos primeros casos de tamaño y traza no se descartan si el usuario o la configuración los piden expresamente para esa temática.

Precedencia:

1. Preferencia del usuario para la temática.
2. Modelo configurado para la temática (`NEXARO_ROUTER_MODEL_<TEMÁTICA>`).
3. Mejor puntuación.

Los pesos por defecto garantizan que el cambio código ↔ general compensa el coste de cambiar (diferencia de idoneidad 0,4 frente a 0,2 + latencia). Entre generalistas igual de aptos gana el que ya respondió.

### 4. Respaldo (gateway)

- El router envía `model_fallbacks`: los siguientes de la clasificación, como mucho 2, solo instalados.
- El gateway los prueba en orden **solo si aún no se ha emitido contenido**:
  - ante un error del proveedor con ese modelo, como un tiempo agotado o un 500;
  - ante un modelo desinstalado a mitad de camino;
  - ante una respuesta que termina sin contenido.
- Un proveedor caído abre su cortacircuitos y corta la cadena, sin efecto cascada.
- Hay además un **cortacircuitos por modelo**, con el mismo umbral y cooldown que el del proveedor: un modelo que falla repetidamente deja de elegirse hasta su sonda.
- Una elección explícita del usuario **nunca** recibe respaldo ni se pausa.
- El usuario puede desactivar el respaldo del router (`router_fallback: false`).
- El respaldo entre proveedores (local → nube) sigue en ADR-0048 y en la política del gateway: no cambia aquí.

### 5. Observabilidad y privacidad

- **Respuesta del chat.** Lleva en `routing`:
  - temática, confianza, si es ambigua o mixta;
  - modelo y motivo;
  - respaldo y descartados con motivo;
  - modelo anterior y si ha cambiado;
  - tiempo de selección y modelo que respondió.
- **Fragmento final del streaming.** Dice qué modelo respondió y cuántos respaldos hicieron falta.
- **Log.** Una línea `router` con esos metadatos y la línea `chat` con `fallbacks_used`. **Nunca el texto.**
- **Memoria.** El modelo anterior por conversación vive en memoria (2 048 conversaciones, LRU), sin migración. Tras un reinicio, el primer turno decide sin coste de cambio. Al reiniciar también se pierde la caché caliente de Ollama si se reinicia Ollama; si no se reinicia, la pérdida es solo de este dato.

### 6. Python y Rust

- **Referencia.** Python decide en producción.
- **Port.** El crate `nexaro-router` es un port completo (clasificación, puntuación y decisión) que lee el mismo JSON.
- **Comprobación.** `contracts/fixtures/router-cases.json` se genera con Python (`scripts/router_fixtures.py`): `cargo test` lo comprueba y el test de Python detecta deriva. El CI ejecuta además un fuzz diferencial de la clasificación (`scripts/router_fuzz.py`, 5 000 mensajes por ejecución).
- **Sin migración a Rust.** No se migra la decisión a Rust: el router supone menos del 1 % del tiempo de una petición (PR #122).

## Consecuencias

- **Más cambios de modelo que con ADR-0047.** Un cambio de temática real (código ↔ general) vuelve a leer el historial. Es el coste aceptado de la política.
- **Lo que hay que medir en el equipo de despliegue:**
  - cuántos cambios hay por conversación;
  - la primera palabra en los turnos con cambio frente a los turnos sin cambio (`prompt_cached_tokens` en los logs, PR #127).
- **Las preferencias entre generalistas solo tendrán efecto con datos.** Existirán cuando haya un archivo de calidad medido o lo configure el usuario.
- **ASSUMPTION.** El backend corre en un solo proceso (como en `compose.yaml`). Con varios procesos, el modelo anterior se recordaría por proceso.
- **VERIFY.** Las capacidades declaradas del catálogo están resumidas de las fichas de los fabricantes. Revisar si cambian o al añadir familias.
