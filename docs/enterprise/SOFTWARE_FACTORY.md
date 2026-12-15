# Fábrica de software sobre Enterprise Agent Platform

- **Decisión:** [ADR-EAP-004](../decisions/ADR-EAP-004-software-factory-on-eap.md)
- **Fecha:** 2026-12-13
- **Base:** `main` en `3408380` y M1 de EAP. Nada de este documento está implementado, salvo lo
  marcado como «existe».

## 1. Qué existe hoy

| Pieza | Dónde | Estado |
|---|---|---|
| Encargos: brief → requisitos → horas → presupuesto → propuesta | `products/factory/service.py`, `assist.py`, `routers/factory.py`, migración 0020 | Existe (ADR-0036) |
| Workspaces de agentes | `products/agent_runtime/workspaces.py` | Existe |
| Aprobaciones de uso único ligadas a un digest | `products/agent_runtime/approvals.py`, migración 0023 | Existe (ADR-0050) |
| Ejecutor sin red, uid 10002, Landlock | `products/agent_runtime/executor.py`, `process.py`, servicio `executor` | Existe (ADR-0051); solo `python.run` y `python.unittest` |
| NEXARO Router y registro de modelos | `packages/ai_gateway/router.py`, `model_catalog.py`, `model_registry.py` | Existe |
| Contratos de tareas, mensajes, herramientas y autonomía | `products/agent_runtime/contracts.py` | Existe en la rama M1 |
| PatchSet (cambios de código con hashes) | ADR-0042 | Solo diseño (propuesta) |
| Imagen del ejecutor con `git` y analizadores | — | No existe: usa la del backend |

## 2. Modos

Cada modo es una definición declarativa (pasos, agente de cada paso, herramientas permitidas,
puntos de aprobación) que ejecuta el motor de tareas de EAP. La Fábrica no tiene motor propio.

**AUDIT.** Repositorio a analizar → workspace → análisis → hallazgos → informe.

- Es de solo lectura. Se verifica comparando el hash del árbol del workspace antes y después: si
  cambia, la ejecución falla.
- El informe es Markdown determinista generado a partir de los hallazgos. El modelo solo añade
  resúmenes y explicaciones, marcados como tales.

**EVOLVE.** Petición de cambio → análisis de impacto → PatchSet → tests en el ejecutor → revisión
→ aprobación → aplicación en una rama local del workspace → PR (si está autorizada).

- No toca nunca la rama por defecto ni fusiona.

**BUILD.** Encargo → proyecto base desde plantilla → iteraciones de EVOLVE.

- Las plantillas parten del trabajo de `feat/project-factory-templates-v2`, portado, no fusionado.
- Generar aplicaciones completas depende de la decisión sobre modelos en la nube (NEEDS_HUMAN).

## 3. Agentes

Son 5 roles, registrados como versiones inmutables en el registro de M2. La especialización por
stack va en el prompt de la versión, no en un agente nuevo.

| Rol | Cubre del prompt original | Herramientas (M6) | Escribe |
|---|---|---|---|
| `factory.planner` | Factory Manager, Product Manager, Project Manager | lectura de encargo y repo | No |
| `factory.architect` | Software Architect, Database Architect, API Engineer (diseño) | lectura de repo | No |
| `factory.engineer` | Backend, Frontend, Full-Stack, API Engineer (código), Documentation | lectura, `patch.propose` | Solo propone un PatchSet |
| `factory.qa` | QA Engineer, Debugging Agent | lectura, tests, analizadores | No |
| `factory.reviewer` | Code Reviewer, Security Engineer (revisión) | lectura, salida de analizadores | No; responde `accept`, `redo` o `escalate` (como el supervisor de M7) |

**DevOps Engineer y Release Manager** no tienen rol: sus tareas (construir imágenes, desplegar)
están fuera de alcance (ADR-EAP-004 §9).

**Modelos.** Cada rol declara una capacidad, no un modelo:

| Rol | Capacidad que pide |
|---|---|
| `planner`, `architect` | Razonamiento general |
| `engineer`, `qa` | Código |
| `reviewer` | Análisis de código |

El NEXARO Router elige el modelo según lo que haya instalado. No se fija una lista de modelos.

## 4. Herramientas nuevas (contratos de M6)

| Herramienta | Efecto | Dónde corre | Aprobación |
|---|---|---|---|
| `repo.fetch` | Clona en el workspace (`--depth 1`, sin submódulos, LFS ni hooks, límite de tamaño) | Backend | No en AUDIT con repo público; sí con credencial |
| `repo.read` / `repo.search` | Lectura dentro del workspace | Backend | No |
| `analyze.ruff` / `analyze.bandit` / `analyze.gitleaks` / `analyze.semgrep` | Lectura; salida JSON acotada | Ejecutor, sin red | No |
| `python.unittest` | Ejecuta tests | Ejecutor (existe) | Sí (ADR-0050) |
| `patch.propose` | Guarda un PatchSet pendiente | Backend | No |
| `patch.apply` | Escribe en el workspace | Backend | Sí, ligada al digest del PatchSet |
| `git.branch` / `git.commit` | Rama y commit locales en el workspace | Backend | Dentro de la aprobación de `patch.apply` |
| `github.pull_request` | Push de la rama y PR en borrador | Backend | Sí, por operación. **NEEDS_HUMAN:** tipo de credencial (PAT de grano fino o GitHub App) |

Ninguna herramienta acepta un comando libre: el servidor traduce la operación a `argv`.

**Bases de vulnerabilidades sin red.** `pip-audit`, Trivy y OSV necesitan red para descargar la base
de vulnerabilidades. En F1 no se incluyen. **NEEDS_HUMAN:** instantánea offline o red con
aprobación.

## 5. Fases

Las fases de la Fábrica (F) encajan en la ruta crítica de EAP:
M1 → M2 → M4 → M6 → **F1** → M3 → **F2** → M5 → **F3** → M7 → **F4**…

| Fase | Requiere | Entrega | Criterio de aceptación (medible) |
|---|---|---|---|
| **F1 AUDIT determinista** | M4, M6 | `repo.fetch`, analizadores en una imagen de ejecutor propia, `factory_repositories`, `factory_findings`, informe, vista en `#/factory` | Mismo commit → mismas huellas; 0 hallazgos sin evidencia de herramienta; árbol del workspace sin cambios; un repo con vulnerabilidades conocidas (fixture propia) detecta todas las sembradas; tests de aislamiento entre organizaciones |
| **F2 AUDIT con explicación IA** | M2, M3 | `planner` y `reviewer` registrados; resumen y prioridad propuestos | Toda cita `archivo:línea` del modelo existe en el workspace; con el modelo falso, la salida es determinista en los tests |
| **F3 EVOLVE mínimo** | M5, ADR-0042 aceptada | PatchSet, tests en el ejecutor, revisión, aprobación, rama local | Un cambio en un repo Python de prueba: PatchSet → tests verdes → aprobado → aplicado; una aprobación con otro digest se rechaza; un fallo deja el workspace como estaba |
| **F4 PR en GitHub** | F3, credencial decidida | `github.pull_request` en borrador | La PR nunca va a la rama por defecto; nunca se fusiona; la credencial no aparece en logs ni en el workspace |
| **F5 BUILD desde plantillas** | F3, decisión sobre modelos | Tres plantillas (web estática, API, full-stack) + iteraciones de EVOLVE | Por definir cuando se decidan los modelos |

**ASSUMPTION:** F1 en el T480 debería tardar menos de 5 min con un repo del tamaño de NEXARO. Se
medirá; si no se cumple, se ajusta el alcance de los analizadores, no el hardware.

### Estado de F1 (2026-12-14): backend hecho; la vista `#/factory` pasa a F1b

**Hecho:**

- **`products/factory/audit.py`:** extracción segura, analizadores, huellas, almacenamiento e
  informe.
- **`apps/api/nexaro_api/factory_audit.py`:** descarga, workspace, ejecutor y pasos del motor M4.
- **API en `/api/organizations/{org}/factory`.**
- **Migración `0036_factory_audit`.**
- **Tests:** 16. Los cinco criterios de aceptación tienen test:
  - **Reproducible:** el mismo tarball da las mismas huellas.
  - **Solo herramientas:** todo hallazgo es de Ruff, Bandit o detect-secrets.
  - **Solo lectura:** un analizador que escribe en el árbol hace fallar la auditoría.
  - **Detecta lo sembrado:** las cinco vulnerabilidades de la fixture (`shell=True`, `pickle`,
    nombre no definido, clave AWS y clave privada).
  - **Aislamiento:** otra organización recibe 404.

**Desviaciones respecto a §4 y ADR-EAP-004:**

| Plan | Hecho | Motivo |
|---|---|---|
| `repo.fetch` con `git clone --depth 1` | Tarball del commit fijado (`api.github.com` → `codeload.github.com`), sin redirecciones | Sin `git` en la imagen ni hooks; solo dos hosts fijos |
| Imagen de ejecutor propia | Misma imagen con `requirements/audit.txt` (`INSTALL_AUDIT=1` por defecto) | El ejecutor ya usa la imagen del backend; otra imagen se justificará si pesa |
| Ruff, Bandit, gitleaks, Semgrep | Ruff (E9, F, B), Bandit y detect-secrets como `python3 -m ...` | El ejecutor solo admite `python3`; gitleaks es un binario y Semgrep necesita gestión de reglas. Ambos quedan para después |
| Herramientas de M6 concedidas a un agente | Pasos fijos del motor autorizados al lanzar (`agents:run`) | No hay modelo que elija herramientas; las concesiones de M6 son para agentes |

**No verificado aquí:**

- Los analizadores dentro del ejecutor real, con Landlock y sin red. Los tests los ejecutan en un
  proceso local sobre el mismo workspace.
- La descarga real desde GitHub. Los tests usan un tarball fijo.

**Límites:**

- Repositorios de hasta 5.000 ficheros y 50 MB; se omiten los ficheros de más de 1 MB.
- Salida de 256 KB por analizador; si se supera, el paso falla con `analyzer_output_truncated`.

## 5b. Modo QUOTE: agente de presupuestos (decisión del propietario, 2026-12-14)

El propietario pidió un agente que prepare presupuestos de encargos, en EAP y con autonomía L3.
Es una versión del rol `factory.planner` (no un sexto rol, §3) con un flujo fijo:

1. requisitos propuestos por el modelo (`assist.parse_requirements`);
2. desglose con horas y requisitos cubiertos (`assist.parse_work_items`);
3. comprobaciones deterministas (`quote.run_checks`);
4. borrador inmutable (`factory_quote_drafts`): efecto de riesgo bajo, en L3 sin aprobación;
5. aplicar el borrador al encargo: solo una persona, desde la API.

El agente nunca fija tarifa, imprevistos ni IVA, nunca crea la propuesta en Writing y nunca envía
nada al cliente. L4 sigue desactivado (AUTONOMY_MODEL §6).

| PR | Entrega | Estado |
|---|---|---|
| Q1 | `organization_id` en encargos (0037) | PR #199 |
| Q2 | Borradores, comprobaciones y API (0038) | esta rama |
| Q3 | Ejecución en el motor de EAP con modelo + batería de 10 briefs | Requiere M3 |
| Q4 | Vista en `#/factory` | Pendiente |

## 6. Pendiente de decisión (NEEDS_HUMAN)

1. Modelos en la nube para EVOLVE y BUILD (coste y privacidad del código).
2. Credencial de GitHub: PAT de grano fino o GitHub App.
3. Bases de vulnerabilidades sin red.
4. Propiedad de la Fábrica para usuarios que no son administradores (ADR-EAP-004 §7).
5. Triage de las ramas antiguas de la Fábrica dentro de ADR-EAP-003.
