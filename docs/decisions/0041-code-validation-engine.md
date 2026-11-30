# ADR-0041: Code Validation & Self-Correction Engine

- **Estado:** Aceptada (fases 1.5 y 2 implementadas; 3-8 pendientes)
- **Fecha:** 2026-11-30
- **Auditoría:** `docs/code-validation/AUDIT.md`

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
   de la auditoría). Único componente con acceso a Docker, vía socket proxy restringido, sin
   puertos publicados; un contenedor efímero por ejecución con los límites de
   `scripts/quality_eval.py`. El backend sigue sin socket de Docker.
6. **Intentos:** 1 generación + `NEXARO_CODE_MAX_RETRIES` correcciones (2 por defecto = 3
   intentos). ASSUMPTION documentada: el encargo decía «máximo 3 intentos» y `MAX_RETRIES=2`.

## Consecuencias

- La validación estática ya detecta los fallos del §1 del encargo que no necesitan ejecución.
  Lo que sí la necesita (la regex acepta lo que debe, la función devuelve `bool`) queda
  `PARTIAL`/`UNVERIFIED` hasta la Fase 3, y el informe lo dice.
- Heurísticas con límites conocidos: los nombres sin definir se buscan sin distinguir ámbitos
  (menos falsos positivos y algún falso negativo; Ruff `F821` en el sandbox lo completará) y el
  riesgo de ReDoS solo detecta la forma «grupo repetido de un átomo repetido».
- La continuidad del router puede mantener el modelo coder en un seguimiento que no era de
  código si usa esas palabras («añade una frase»): se acepta; el coder responde igual de bien.
