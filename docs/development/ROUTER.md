# NEXARO Router: selección de modelo por temática

Decisión: [ADR-0049](../decisions/0049-router-topic-per-turn-with-switch-cost.md). Este documento explica cómo funciona, cómo se configura y cómo se comprueba.

## Qué hace en cada mensaje

Con el modelo «Según la tarea» (`model: "router"`):

1. **Clasifica** el mensaje en una de 8 temáticas: ciberseguridad, programación, datos, ciencias, investigación, redacción, razonamiento y general.
   - Da una confianza de 0 a 1.
   - Marca el mensaje como ambiguo si la confianza es baja.
   - Indica una segunda temática si la tarea es mixta.
   - Es local, sin modelo y sin red.
2. **Hace inventario** de los modelos instalados en el proveedor.
   - Lo declarado por el fabricante: especialidades, multimodal, traza de razonamiento, contexto.
   - Lo medido: cargado, parámetros, contexto real, velocidad observada, en pausa por fallos.
3. **Puntúa** cada candidato y **descarta** con motivo los que no pueden responder.
4. **Decide** en este orden: tu preferencia para esa temática, la configurada, y si no, la mejor puntuación.
   - La puntuación incluye el **coste de cambiar** el modelo que respondió el turno anterior.
5. **Envía** el historial completo al modelo elegido, con una **cadena de respaldo** de 2 modelos instalados.
6. **Devuelve** la decisión en `routing` y registra una línea `router` con metadatos. **Nunca el texto.**

Una elección manual de modelo tiene prioridad y nunca se sustituye ni recibe respaldo.

### Proveedor del inventario

El inventario es el del **proveedor principal** (el primero de `AI_PROVIDER_ORDER`), sea Ollama o
Colibrì (ADR-0061). Con `AI_PROVIDER_ORDER=colibri,ollama` los candidatos son los modelos que sirve
Colibrì: sin ficha declarada en `router_rules.json` (no se le suponen especialidades), con el
contexto que informa Colibrì y la velocidad observada. Un proveedor secundario solo actúa como
respaldo de la cadena configurada; el router no mezcla modelos de varios proveedores (propuesta
pendiente en el ADR-0061).

## Configuración (`.env`)

| Variable | Por defecto | Qué hace |
|---|---|---|
| `NEXARO_ROUTER_MODEL_<TEMÁTICA>` | vacío | Modelo exacto para esa temática (si está instalado) |
| `NEXARO_ROUTER_WEIGHTS` | `topic=1,quality=0.5,latency=0.2,memory=0.05,cost=0.1,switch=0.2` | Pesos de la puntuación; `switch=0` = elegir solo por temática en cada turno |
| `NEXARO_ROUTER_CONFIDENCE_THRESHOLD` | `0.5` | Confianza mínima; por debajo el mensaje es ambiguo |
| `NEXARO_ROUTER_MAX_PARAMS_B` | `8` | Tamaño máximo que el router elige por su cuenta |
| `NEXARO_ROUTER_QUALITY_FILE` | vacío | JSON `{"modelo": {"temática": 0-1}}` con calidad **medida** |

Sin archivo de calidad, todos los modelos tienen calidad neutra (0,5): el router no inventa que uno redacte mejor que otro.

Las reglas (señales, niveles y catálogo declarado) están en `packages/ai_gateway/router_rules.json`. Python y Rust leen ese mismo archivo.

En el chat, cada usuario puede fijar un modelo por temática y desactivar el respaldo desde el selector de modelo («Preferencias del router»). Estos ajustes se guardan en el navegador, y el servidor solo los aplica a modelos instalados.

## Qué ve el usuario

- **Bajo cada respuesta**, una línea («Según la tarea (programación): respondió qwen2.5-coder:3b») que se despliega en:
  - temática detectada y confianza;
  - modelo seleccionado y motivo;
  - respaldo y estado;
  - modelos descartados y por qué.
- **En Modelos → NEXARO Router:**
  - capacidad declarada de cada modelo;
  - si está cargado, su velocidad observada y su contexto;
  - su estado (disponible, en pausa o excluido con motivo);
  - los pesos vigentes.
- **API:** `GET /api/router/models`. Necesita sesión y no incluye datos de conversaciones.

## Pruebas

| Qué | Dónde |
|---|---|
| 8 temáticas, ambiguos, mixtos, selección, preferencias, cambio entre turnos, respaldo, sin candidatos | `tests/unit/test_ai_router.py` |
| Inventario declarado/medido | `tests/unit/test_model_catalog.py` |
| Respaldo por modelo y cortacircuitos en el gateway | `tests/unit/test_gateway_model_fallback.py` |
| Router dentro del chat, memoria por conversación, privacidad del log | `tests/unit/test_router_service.py` |
| De punta a punta con la API (historial, respaldo, cortacircuitos, preferencias, streaming) | `tests/integration/test_router_temperature.py` |
| Paridad Python/Rust | `tests/unit/test_cross_language_router.py`, `cargo test -p nexaro-router`, `scripts/router_fuzz.py` |
| Ollama real (opcional) | `tests/integration/test_router_ollama_live.py` |
| Modelos de Colibrì como candidatos (HTTP simulado) | `tests/integration/test_colibri_gateway.py` |
| Interfaz | `tests/frontend/e2e.mjs` (router y temperatura), `tests/frontend/browser.mjs` (Modelos) |

### Paridad Python/Rust

```bash
python scripts/router_fixtures.py --check   # el fixture coincide con Python
cargo test -p nexaro-router                 # Rust coincide con el fixture
cargo build -q -p nexaro-router --example classify_stdin
python scripts/router_fuzz.py --cases 20000 --seed 7
```

Resultado medido el 2026-12-06: **100 000 mensajes** aleatorios (5 semillas) con **0 diferencias**. Había incluido una diferencia con la «İ» turca: con IGNORECASE, Python la pliega a «i» y el crate regex no. Se corrigió pasando el texto a minúsculas Unicode completas en ambos lenguajes. El CI repite el fuzz con 5 000 mensajes y una semilla distinta en cada ejecución.

### Contra Ollama real

En el equipo con Ollama, desde la raíz del repositorio y con el entorno de desarrollo:

```bash
NEXARO_TEST_OLLAMA_URL=http://127.0.0.1:11434 pytest tests/integration/test_router_ollama_live.py -v
```

No descarga ni borra modelos. Genera una respuesta de como mucho 8 tokens.

## Benchmark Python frente a Rust

```bash
cargo build --release -q -p nexaro-router --example bench
python scripts/bench_router_topics.py --rounds 20
```

Medido el 2026-12-06 en el entorno de CI de desarrollo (2 vCPU, Python 3.12, Rust 1.97 release). Hay 32 mensajes (31 del contrato y uno largo de unos 3 000 caracteres) y 5 candidatos. Son tres ejecuciones:

| Medida | Python (µs/llamada) | Rust (µs/llamada) | Rust más rápido |
|---|---:|---:|---:|
| Clasificación | 98–120 | 7–10 | 10–16 veces |
| Decisión completa | 117–167 | 9–12 | 10–20 veces |

**Conclusión:** la decisión en Python cuesta unos 0,1–0,2 ms. En el equipo de despliegue, una respuesta tarda segundos: la primera palabra va de 1,5 a 65 s, medido el 2026-12-06. La diferencia con Rust es inferior al 0,01 % del turno. No compensa activar Rust como motor de decisión: sigue como implementación verificada por paridad, para un modo sombra o para otros clientes.

El tiempo de selección real **incluye** consultar el inventario a Ollama (`/api/tags`, `/api/ps`; `/api/show` con caché). Cada respuesta lo trae en `routing.select_ms`.

## Lo que falta medir en el equipo de despliegue

- **Cambios de modelo.** Cuántos hay por conversación y cuánto cuestan: `prompt_tokens` frente a `prompt_cached_tokens` en las líneas `chat` del log, en turnos con `switched=True` y sin él.
- **Calidad por temática.** Para que las preferencias entre generalistas se basen en datos, hay que medirla y cargarla con `NEXARO_ROUTER_QUALITY_FILE`.
- **Ollama del perfil `ollama`.** El servicio incluido en `compose.yaml` tiene `OLLAMA_MAX_LOADED_MODELS=1`, así que cada cambio de modelo también descarga y carga. El Ollama externo que se usa hoy no tiene ese límite.
