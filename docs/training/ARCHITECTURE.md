# NEXARO Training — arquitectura

Decisiones en [ADR-TRAIN-001](../decisions/ADR-TRAIN-001-training-engine.md) y
[ADR-TRAIN-002](../decisions/ADR-TRAIN-002-linucb-model-selection.md). Auditoría en [AUDIT.md](AUDIT.md).

## Vista general

```
                 ┌────────────────────────── backend (sin dependencias de ML) ──────────────────────────┐
 Administrador ─▶│ /api/admin/training/...  →  packages/nexaro_training/                                   │
 (sesión, MFA)   │   sources   catálogo y licencias (docs/training/sources.json → tabla)                    │
                 │   datasets  importar → normalizar (messages) → validar → hash → duplicados → PII →      │
                 │             cuarentena → split determinista train/val/test                               │
                 │   registry  versiones Draft→Training→Evaluation→Approved/Rejected→Production→Archived    │
                 │   evaluation  quality_eval.py → informe → puerta «no peor que la base» → quality del router│
                 │   linucb    estimación por modelo y contexto → componente `quality` (modo sombra/activo)  │
                 └───────────────┬───────────────────────────────────────────────────────▲──────────────┘
                                 │ trabajo `queued` en la BD                             │ métricas, estado
                                 ▼                                                       │
                 ┌──────────── trainer (perfil Compose `training`, apagado) ─────────────┴──────────────┐
                 │ torch CPU + transformers + peft + trl · sin red · sin socket Docker · límites RAM/CPU │
                 │ volumen nexaro_training (datos, checkpoints, adaptadores)                           │
                 └──────────────────────────────┬──────────────────────────────────────────────────────┘
                                                ▼ tras aprobación humana
                 Qwen: fusionar → GGUF (llama.cpp) → ollama create   ·   Llama 3.2: ADAPTER en Modelfile
                                                ▼
                 Ollama (`ollama-local`) → evaluación de nuevo → catálogo del router (paridad Rust)
```

## Reglas

- **Nunca se entrena dentro de un endpoint.** La API solo encola.
- Datos de entrenamiento fuera de git (volumen `nexaro_training`); en el repo, solo metadatos.
- Nada entra en un dataset sin `status: approved` en el catálogo; nada de usuarios sin curación humana.
- Solo un administrador con sesión aprueba y publica; claves de API y agentes, no.
- Rollback: reactivar la versión anterior en `Production` (el modelo anterior sigue en Ollama).

## Incrementos (orden revisado, ADR-TRAIN-001 D4)

| # | Incremento | Entregable | Dependencias nuevas |
|---|---|---|---|
| 1 | Arquitectura y catálogo | Esta carpeta, ADR-TRAIN-001/002, `sources.json` + test | Ninguna |
| 2 | **Evaluación comparativa** | Mapeo caso→temática, conversor a `quality` del router, línea base de los modelos instalados y de los candidatos, preguntas factuales para D3 | Ninguna |
| 3 | Dataset Manager | `packages/nexaro_training/datasets.py`, migración de catálogo y versiones | Ninguna |
| 4 | Validación, licencias y versionado | PII, prompt injection, cuarentena, split por hash | Ninguna |
| 5 | Pipeline de entrenamiento | Servicio `trainer`, LoRA en CPU sobre 0,5–1,5B para validar el pipeline | `torch` (CPU), `transformers`, `peft`, `trl`, `datasets`, `accelerate` (solo en la imagen `trainer`) |
| 6 | Registro de modelos | Estados, historial, rollback | Ninguna |
| 7 | Feedback y LinUCB | Corrección en la valoración, cola de curación, LinUCB en modo sombra | Ninguna |
| 8 | Integración con el router | Modelos aprobados en el catálogo, paridad Rust | Ninguna |
| 9 | Training Center | Vista en Administración (ES Modules, diseño actual) | Ninguna |
| 10 | Seguridad, pruebas y release | Pruebas de regresión y de seguridad, documentación | Ninguna |

## Perfiles de especialización

Los perfiles del prompt maestro son configuración sobre las 8 temáticas del router, no un modelo por
perfil:

| Perfil | Temática del router |
|---|---|
| GENERAL AI | `general` |
| SOFTWARE ENGINEERING | `coding` |
| CYBERSECURITY | `cybersecurity` |
| DATA ANALYSIS | `data` |
| TECHNICAL RESEARCH | `research` |
| AI AGENTS | Agentes de EAP (no es temática del router) |
| SYSTEM ADMINISTRATION | **NEEDS_HUMAN:** temática nueva (cambia `router_rules.json` y la paridad Rust) o asignarla a `coding` |

Un perfil solo recibe un adaptador propio cuando la evaluación demuestra que elegir otro modelo o
cambiar el prompt no basta.
