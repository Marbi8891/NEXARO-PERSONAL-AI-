# Evaluación con el modelo real (ADR-0041, Fase 8)

`scripts/code_validation_eval.py` mide el Code Validation Engine por el mismo camino que el
producto. Para cada caso de `scripts/eval/code_cases.json`:

1. **Generación:** `/api/chat` con el agente Desarrollador (NEXARO Router o `--model`).
2. **Validación y autocorrección:** `/api/code/validate` con el modelo que generó, ejecutando en
   el sandbox.
3. **Tests ocultos:** los define el caso y el modelo no los ve. Se pasan en un contenedor
   desechable al código del primer intento y al del entregado.

**Por qué hay tests ocultos.** `VERIFIED` significa que pasan los tests *que escribió el
modelo*, que pueden ser flojos o estar mal. Los ocultos dicen si el código es correcto de verdad
y si la autocorrección lo mejora o solo arregla sus propios tests. Cada test oculto tiene una
solución de referencia que lo aprueba y una solución errónea que lo suspende
(`tests/unit/test_code_validation_eval.py`): si no, la medición mentiría.

## Ejecutarlo (ThinkPad, PowerShell 7)

Requisitos: NEXARO arrancado **con** `compose.sandbox.yaml`, la imagen `nexaro-sandbox-python:1`
construida y Python 3.10 o superior en Windows (solo biblioteca estándar).

```powershell
$env:NEXARO_EVAL_EMAIL = "tu@correo"
python scripts\code_validation_eval.py --url http://127.0.0.1:8002 --model qwen2.5-coder:3b --report eval-out\codigo.md
```

- La contraseña la pide sin mostrarla (o `NEXARO_EVAL_PASSWORD`).
- `--cases fizzbuzz,email` evalúa solo esos casos.
- `--no-hidden` lo ejecuta sin Docker en el anfitrión.
- `--keep` conserva las conversaciones de prueba; por defecto se borran, y con ellas sus
  validaciones.

**Tiempo:** cada caso es una generación más hasta dos correcciones. Con las cifras de Empleo en
el ThinkPad (136-166 s por generación), calcula entre 3 y 8 minutos por caso.

## Lectura del informe

| Métrica | Qué dice |
|---|---|
| VERIFIED en el 1.er intento / al final | Cuántos casos pasan sus propios tests, sin corregir y tras corregir |
| Fallaban y la autocorrección los arregló | La tasa de corrección: de los que fallaban, cuántos dejaron de fallar |
| Tests ocultos 1.er intento → final | Si el código es correcto de verdad, y si la corrección lo mejora |
| VERIFIED pero suspenden los tests ocultos | Tests del modelo demasiado flojos: el falso positivo que hay que vigilar |
| Parados por presupuesto de contexto | Correcciones que no cabían en `num_ctx` (ver abajo) |

## Hallazgo: con `OLLAMA_NUM_CTX=4096` la corrección casi nunca cabe

Al probar el script contra el backend real, con un modelo guionizado, aparecieron dos cosas:

1. **Fallo, ya corregido.** El presupuesto del prompt de corrección no descontaba el prompt de
   sistema de la plataforma (3.077 caracteres). Un prompt de 6.263 caracteres llegaba al modelo
   con un presupuesto de 6.144, y Ollama lo habría recortado sin avisar. Ahora se descuenta y,
   si no cabe, la validación se para con `context_budget` y lo dice.
2. **Consecuencia.** Con `num_ctx` 4096 y 2.048 tokens reservados para la salida, el bucle
   dispone de ~3.065 caracteres. Incluso el caso más pequeño (fizzbuzz, dos archivos) necesita
   ~3.200: se para sin corregir. Con 8192 corrige y queda `VERIFIED` (comprobado en ambos casos).

| `OLLAMA_NUM_CTX` | Caracteres para el bucle | fizzbuzz |
|---|---|---|
| 4096 | 3.065 | `FAILED`, parada `context_budget` |
| 8192 | 15.353 | `FAILED` → `VERIFIED` en 2 intentos |

Las opciones están en el ADR-0041 (DECISION REVIEW pendiente).
