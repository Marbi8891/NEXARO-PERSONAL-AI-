# Auditoría técnica — NEXARO Training (incremento 1)

- **Fecha:** 2026-12-15
- **Alcance:** solo lectura de `C:\Users\pc\NEXARO-main` (`main` en `1252d3b4`, PR #186) y de los
  contenedores en ejecución del equipo de despliegue. Sin cambios en código, sin descargas, sin
  entrenamientos.
- **Etiquetas:** VERIFICADO (comprobado en código, salida de comandos o fuente oficial), ASSUMPTION
  (suposición), VERIFY (pendiente de comprobar).

## 1. Estado del repositorio

- Copia de despliegue: `C:\Users\pc\NEXARO-main`, rama `feat/iam-hardening-1.0` en el mismo commit que
  `main`. Los 730 archivos que aparecen modificados solo difieren en finales de línea (CRLF): el diff
  ignorando espacios está vacío. VERIFICADO
- El clon `C:\Users\pc\NEXARO-PERSONAL-AI` está parado en el 2026-11-23: no es base de trabajo.
- 801 archivos versionados, 1.385 funciones `test_`, 35 migraciones por motor (SQLite/PostgreSQL).

## 2. Arquitectura relevante

| Pieza | Estado | Reutilización |
|---|---|---|
| NEXARO Router (`packages/ai_gateway/router.py`, `router_rules.json`) | Determinista, 8 temáticas, puntuación `topic/quality/latency/memory/cost/switch` | `quality` es la entrada para la calidad medida (evaluación) |
| Crate Rust `nexaro-router` | Modo sombra/pruebas; recibe `quality` como dato | Paridad garantizada si `quality` se calcula fuera |
| `scripts/quality_eval.py` + `scripts/eval/cases.json` | 42 casos, `seed=42`, código ejecutado en sandbox sin red | Base del Evaluation Engine |
| `apps/api/nexaro_api/model_registry.py` (APEX A3) | Calculado en vivo; sin versiones | Base del registro de versiones |
| `message_feedback` (migración 0028, ADR-0057) | Valoración `-1/1` + motivo cerrado; informe con `MIN_SAMPLE=20` | Fuente de candidatos para datasets (con curación) |
| `models_feedback`, LinUCB | **No existen** | VERIFICADO con `git grep` |
| Entrenamiento (`torch`, `transformers`, `peft`, `trl`) | **No existe** | VERIFICADO |

## 3. Hardware (salida de comandos en el equipo, 2026-12-15)

- CPU Intel Core i7-8565U, 4 núcleos / 8 hilos; 31,8 GB de RAM; Intel UHD Graphics 620. VERIFICADO
- Sin GPU dedicada: QLoRA y bitsandbytes (CUDA) no son viables en local; LoRA en CPU solo es razonable
  con modelos de 0,5B–1,5B y con el servicio parado.
- Inferencia medida: `qwen2.5:3b` a 6,2 tokens/s (`AI_EVALUATION.md`, 2026-11-23).

## 4. Modelos instalados

Ollama en uso por NEXARO (`ollama`, proyecto `ollama-local`): `deepseek-r1:14b`, `gemma3:4b`,
`llama3.2:3b`, `qwen2.5-coder:3b`, `qwen2.5:3b`. VERIFICADO (`ollama list`)

## 5. Incidencia de infraestructura detectada y corregida (2026-12-15)

- **Problema:** había tres Ollama en ejecución. `nexaro-ollama` (perfil `ollama` de este repo) estaba en
  la red `ollama-local_default` con el alias `ollama`, la misma red y el mismo nombre que el contenedor
  `ollama` de `ollama-local`. El backend (`OLLAMA_BASE_URL=http://ollama:11434`) podía resolver
  cualquiera de los dos. VERIFICADO (`docker network inspect`, alias `[nexaro-ollama ollama ollama]`)
- **Efecto:** lista de modelos inestable (4 o 5 según qué instancia respondiera), modelos cargados por
  duplicado y pérdida de la caché de prompts entre turnos. Probable causa de la lentitud del chat
  observada el 2026-12-06. ASSUMPTION
- **Corrección (aplicada por el propietario):** `docker update --restart=no nexaro-ollama` y
  `docker stop nexaro-ollama`. Comprobado: `ollama` resuelve a una sola IP (la del contenedor
  `ollama`) y `/api/health` responde `ok`. Reversible con `docker start nexaro-ollama`.
- **Por qué no lo evitó el repo:** `scripts/stack.sh` ya aborta ante esta colisión, pero en Windows el
  stack se levanta con `docker compose` desde PowerShell y esa comprobación no se ejecuta.
- Siguen en marcha otros stacks (`nexaro-ai` con su propio Ollama de hasta 8 GiB, `prompt-library`,
  `learning-test`, `nexaro-prueba`, `nexaro-ai-frontend`). Pararlos libera la memoria que necesitaría
  un entrenamiento local. NEEDS_HUMAN

## 6. Licencias

Resultado completo, con URL y fecha de consulta: [`sources.json`](../../packages/nexaro_training/sources.json). Resumen:

- Aprobadas (uso comercial con o sin condiciones): MITRE ATT&CK, CWE, CAPEC, NVD, GitHub Advisory
  Database, documentación de Python, Rust, Docker y FastAPI.
- Cuarentena: OSV (por fuente), OWASP Cheat Sheets (CC-BY-SA), CyberSet (licencia por fila), Fenrir v2.0
  (procedencia), documentación de Linux, Hugging Face como plataforma.
- Rechazadas: SecureCode (CC-BY-NC-SA), CyberStrike (no comercial), cyberstrike-sft-120k.
- Modelos base: `qwen2.5:3b` rechazado (Qwen Research License). Elegida la familia Qwen2.5 1.5B/7B
  (Apache-2.0, ADR-TRAIN-001 D2); Llama 3.2 es válido pero no se adopta (condiciones de marca).

Esto no es asesoramiento legal: antes de comercializar un modelo derivado, revisión por un abogado.

## 7. Riesgos

1. Sin datos propios de entrenamiento: el feedback es de una persona y binario.
2. Hardware: entrenar compite con el servicio; GPU externa choca con Zero Data Retention salvo datos
   públicos o sintéticos.
3. Las fuentes de referencia van a RAG (ADR-TRAIN-001 D3): dependen de terminar la búsqueda híbrida
   (ADR-0058, hoy en propuesta).
4. LinUCB aplazado (ADR-TRAIN-002): con un solo usuario aprendería del ruido; se reconsidera con
   condiciones medibles.
5. Paridad Rust–Python si se cambian reglas o el catálogo del router.
6. Numeración de migraciones entre PR abiertas (ADR-EAP-003).
