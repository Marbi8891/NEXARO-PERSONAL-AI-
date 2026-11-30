# ADR-0041: Code Validation & Self-Correction Engine

- **Estado:** Aceptada (fases 1.5 a 5 implementadas; 6-8 pendientes)
- **Fecha:** 2026-11-30
- **Auditoría:** `docs/code-validation/AUDIT.md` · **Sandbox:** `docs/code-validation/SANDBOX.md`

## Contexto

NEXARO genera código que parece correcto y no lo es: imports que faltan, regex mal construidas,
`unittest` cuando se pidió `pytest`, tests que no corresponden a la implementación, respuestas
truncadas y afirmaciones de «todos los tests pasan» sin haber ejecutado nada. Además, el router
cambiaba de modelo entre la generación y la corrección. La superficie de ejecución de código en
el backend era cero y el sandbox (APEX A9) estaba bloqueado a la espera de una decisión.

## Decisiones

1. **Paquete puro `packages/code_validation`.** Sin FastAPI ni productos (ADR-0001), para que lo
   usen el chat, la API y la Fábrica. No ejecuta código en el proceso del backend: `compile()` y
   `ast` analizan sin ejecutar; las regex solo se compilan (probarlas puede colgar el proceso con
   un patrón catastrófico: eso irá al sandbox).
2. **Validación determinista antes que IA.** Requisitos extraídos con reglas: solo se crean los
   que se reconocen. Un requisito de comportamiento nunca es PASS sin ejecución (como mucho
   PARTIAL). Un LLM que extrae y aprueba sus propios requisitos se estaría validando a sí mismo.
3. **Estados honestos.** `VERIFIED` exige un `ExecutionResult` real con código 0, tests > 0 y
   ninguno fallido, y todos los requisitos en PASS. Sin ejecución el máximo es `NOT_EXECUTED`.
   Las afirmaciones del modelo sin ejecución se señalan; contradichas por la ejecución, son error.
4. **Continuidad del router sin cambio de esquema.** Un mensaje «general» con señal de
   seguimiento («los tests fallan, arréglalo») mantiene la tarea del último mensaje claro del
   usuario (ventana de 3). Una tarea nueva clara o una tarea fijada por la experiencia ganan.
5. **Sandbox (Fase 3): servicio `nexaro-runner`** (decisión del propietario, 2026-11-30, opción B
   de la auditoría). El runner habla con Docker a través de `docker-proxy` (solo API de
   contenedores), sin puertos publicados; un contenedor efímero por ejecución con los límites de
   `scripts/quality_eval.py` más `ulimit`. El backend sigue sin socket de Docker.
   - Va en un **override opcional** (`compose.sandbox.yaml`): el stack por defecto no cambia y
     sigue cumpliendo «sin `docker.sock`» (`test_container_hardening.py`).
   - Los archivos entran por una variable de entorno (≤ 120 KB): con raíz de solo lectura Docker
     no permite copiarlos al contenedor antes de arrancarlo.
   - Sin red en v1: `NEXARO_CODE_SANDBOX_NETWORK_DISABLED=false` hace que el runner no arranque.
6. **Intentos:** 1 generación + `NEXARO_CODE_MAX_RETRIES` correcciones (2 por defecto = 3
   intentos). ASSUMPTION documentada: el encargo decía «máximo 3 intentos» y `MAX_RETRIES=2`.
7. **Bucle de autocorrección (Fase 4, `code_validation/loop.py`).** El modelo se inyecta; la
   corrección pide el mismo modelo que generó. Al modelo le llega el JSON del §8 (errores con
   archivo y línea, requisitos fallidos y la salida real de pytest recortada) y las 9 reglas. Por
   código, no por prompt: un test existente no puede desaparecer ni bajar el número de casos
   (salvo si el intento anterior tenía los tests mal estructurados), se para si no hay progreso
   (código igual a un intento anterior), si no vuelve código o si el prompt no cabe en el
   presupuesto de contexto, y se entrega el mejor intento, no el último. El modelo devuelve solo
   los archivos que cambia; el resto se conserva (menos tokens de salida en CPU).
8. **API y persistencia (Fase 5).** `POST /api/code/validate` responde 202 y la validación corre
   como tarea en segundo plano (minutos en CPU); `GET /api/code/validation/{id}` y `/logs`.
   Una tabla (`code_validations`, migración 23) con informe, historial y archivos finales en JSON,
   del usuario y borrada con él y con su conversación. Una validación en curso por usuario, el
   mismo límite de ritmo que el chat, un hueco de generación por llamada al modelo y un tiempo
   máximo por trabajo; lo interrumpido por un reinicio queda como `error` al arrancar.
   Continuidad: sin modelo explícito, NEXARO Router con tarea «coding». Sin autocorrección para
   el Tutor ni con temas restringidos. Presupuesto del prompt de corrección derivado de
   `OLLAMA_NUM_CTX` menos la salida de código, a ~3 caracteres por token (ASSUMPTION).
   Métricas con los nombres del encargo en memoria, visibles en Administración > Operaciones.

## Consecuencias

- La validación estática ya detecta los fallos del §1 del encargo que no necesitan ejecución.
  Lo que sí la necesita (la regex acepta lo que debe, la función devuelve `bool`) queda
  `PARTIAL`/`UNVERIFIED` hasta la Fase 3, y el informe lo dice.
- Heurísticas con límites conocidos: los nombres sin definir se buscan sin distinguir ámbitos
  (menos falsos positivos y algún falso negativo; Ruff `F821` en el sandbox lo completará) y el
  riesgo de ReDoS solo detecta la forma «grupo repetido de un átomo repetido».
- El proxy filtra rutas de la API de Docker, no su contenido: un runner comprometido podría pedir
  un contenedor privilegiado. Riesgo aceptado y documentado en `SANDBOX.md`.
- El resultado de pytest lo produce el propio código evaluado: protege al anfitrión, no convierte
  en fiable un código hostil (el caso cubierto es un modelo que se equivoca).
- La continuidad del router puede mantener el modelo coder en un seguimiento que no era de
  código si usa esas palabras («añade una frase»): se acepta; el coder responde igual de bien.

## DECISION REVIEW (2026-11-30): contexto para la autocorrección

**Observación.** Con `OLLAMA_NUM_CTX=4096` (la configuración del ThinkPad) y la salida de código
reservada (2.048 tokens), el prompt de corrección dispone de ~3.065 caracteres una vez descontado
el prompt de sistema de la plataforma. Ni el caso más pequeño cabe: la autocorrección se para con
`context_budget` (sin recortar en silencio, que era el fallo corregido). Evidencia en
`docs/code-validation/EVALUATION.md`.

| Opción | Beneficio | Coste / riesgo |
|---|---|---|
| A. `OLLAMA_NUM_CTX=8192` | Corrige casos reales sin tocar código; reversible en `.env` | Más RAM para la caché KV (para un 3B, del orden de cientos de MB: VERIFY con `ollama ps`) y prompts largos más lentos en CPU. Afecta a todo el chat |
| B. Prompt de sistema compacto solo para correcciones | Recupera ~2.500 caracteres sin más memoria | Las correcciones no llevan todas las reglas de la plataforma (identidad, confidencialidad); la petición ya pasó la guardia. Sigue siendo justo para varios archivos |
| C. A + B | Máximo margen | Suma de ambos costes |

**Recomendación:** A, y medir con `scripts/code_validation_eval.py` antes de considerar B. Estado:
pendiente de decisión del propietario.
