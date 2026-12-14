# ADR-EAP-004: La Fábrica de software como producto sobre Enterprise Agent Platform

- **Estado:** Aceptada en lo principal por el propietario (2026-12-13: «Integra la Fábrica dentro de
  Enterprise Agent Platform»). Los puntos marcados **NEEDS_HUMAN** siguen abiertos.
- **Fecha:** 2026-12-13
- **Base:** `main` en `3408380` y la rama `feat/enterprise-m1-architecture-contracts` (M1).
- **Relacionada:** ADR-0036 (Fábrica, fase 1), ADR-0042 (PatchSet, propuesta), ADR-0050
  (aprobaciones), ADR-0051 (ejecutor), ADR-EAP-001/002/003.
- **Detalle de fases:** [docs/enterprise/SOFTWARE_FACTORY.md](../enterprise/SOFTWARE_FACTORY.md)

## Contexto

El prompt maestro «NEXARO SOFTWARE FACTORY» (2026-12-13) pide un dominio `software_factory` propio
con registro de agentes, workflow engine DAG, coordinador, 16 agentes, ejecución aislada con Docker,
integración GitHub y tres modos (BUILD, EVOLVE, AUDIT).

La auditoría en solo lectura de `main` encontró que:

- la Fábrica fase 1 ya existe (`products/factory/`, migración 0020);
- el ejecutor aislado, las aprobaciones y el NEXARO Router ya existen;
- Enterprise Agent Platform (EAP) ya planifica el registro (M2), el orquestador (M3), el motor de
  tareas (M4), la autonomía (M5) y las herramientas (M6).

Un dominio con su propio motor sería la tercera línea de orquestación, junto a EAP y al Agent
Orchestrator de Capacidades 3.0.

## Decisión

### 1. Reparto de responsabilidades

**La Fábrica es un producto de EAP, no una plataforma.**

- **EAP** se encarga de:
  - el registro y las versiones de los agentes;
  - las tareas y su persistencia;
  - la orquestación;
  - las herramientas con contrato;
  - la autonomía L1–L4;
  - las aprobaciones;
  - los presupuestos;
  - la auditoría.
- **La Fábrica** se encarga de:
  - los **modos** (AUDIT, EVOLVE, BUILD), como definiciones declarativas de flujo que ejecuta EAP;
  - la **conexión de repositorios**;
  - los **hallazgos** y los informes;
  - el **vínculo** encargo → proyecto → ejecuciones.

**Sigue en `products/factory/`.** No se crea un dominio `software_factory` ni árbol de directorios
nuevo.

### 2. Lo que la Fábrica nunca crea

La Fábrica no tiene router de modelos, registro de agentes, motor de tareas, sistema de permisos
ni ejecutor propios. Si una necesidad suya no cabe en EAP, se amplía EAP con una ADR `EAP-NNN`.

### 3. Agentes: 5 roles, no 16

Con modelos locales en CPU, 16 agentes serían el mismo LLM con 16 system prompts, y Ollama los
pondría en cola de todas formas. Los 5 roles se registran como versiones en el registro de M2. La
equivalencia con el prompt está en
[SOFTWARE_FACTORY.md §3](../enterprise/SOFTWARE_FACTORY.md#3-agentes).

### 4. Los hallazgos los producen herramientas, no modelos

**En AUDIT, cada hallazgo procede de la salida de una herramienta** (Ruff, Bandit, gitleaks,
Semgrep con reglas versionadas en el repo y tests).

El modelo solo puede:

- agrupar hallazgos;
- explicarlos;
- proponer prioridades.

**Un hallazgo sin evidencia de herramienta se descarta.** Una referencia `archivo:línea` del modelo
se comprueba contra el workspace antes de mostrarla.

Por eso AUDIT funciona con modelos de 3B: lo que no es determinista se queda en la redacción.

### 5. El repositorio entra por el backend y se ejecuta en el ejecutor

**Lo trae el backend.** El ejecutor no tiene red (ADR-0051). El backend clona en el workspace:

- con `--depth 1`, sin submódulos, sin LFS y sin hooks;
- con límite de tamaño;
- solo repositorios públicos en la primera fase.

**Lo ejecuta el ejecutor.** Las herramientas corren allí como operaciones tipadas nuevas (M6), sin
comandos libres.

**Hace falta una imagen nueva.** La actual es la del backend (`python:3.12-slim`, sin `git` ni
analizadores). Para el ejecutor se usará una imagen propia, que deja de compartir la del backend,
con versiones fijadas y sin red en ejecución.

### 6. Autonomía y aprobaciones

Se aplica la tabla L1–L4 de EAP M1.

- **AUDIT** usa solo herramientas de lectura y análisis. Se permite desde L2 sin aprobación
  individual.
- **Aplicar un PatchSet** (EVOLVE) consume una aprobación de ADR-0050 ligada al digest del PatchSet.
- **Publicar** (push, abrir una PR) necesita una aprobación por operación.
- **Fusionar y desplegar** no lo hace nunca la Fábrica.

### 7. Datos

**Sin tablas paralelas de ejecuciones.** Las ejecuciones van en `agent_runs`, ampliada según
ADR-EAP-002.

**Tablas propias de la Fábrica**, todas con `organization_id NOT NULL` y FK compuestas (ADR-0005):

- `factory_repositories`;
- `factory_findings`, con estos campos:
  - severidad: `critical`, `high`, `medium`, `low`, `informational`;
  - estado;
  - herramienta y regla;
  - ruta y línea;
  - huella estable para deduplicar.

**Choque de modelos de propiedad.** La fase 1 guarda por propietario (`owner_user_id`), mientras que
EAP exige organización. Hoy solo los administradores tienen espacio «Personal» (ADR-0035).

**VERIFY** en la fase F1: añadir `organization_id` a `factory_engagements` de forma aditiva,
rellenándolo con el espacio personal, sin romper las rutas actuales. Si no se puede para usuarios
que no son administradores, la propiedad de la Fábrica pasa a ser **NEEDS_HUMAN**.

**Resuelto (2026-12-14, migración 0037):** `organization_id` opcional en `factory_engagements`,
rellenado solo cuando el propietario tiene una única organización activa. La visibilidad sigue
siendo del propietario (la tabla entra en `PERSONAL_OPTIONAL` del guardián de esquema, como
`conversations`). Un usuario sin organización puede seguir usando los encargos, pero no podrá
lanzar el agente de presupuestos hasta tener una: eso queda pendiente con el punto 4 de
`SOFTWARE_FACTORY.md` §6.

### 8. Modelos

- Se usa solo el NEXARO Router existente.
- **ASSUMPTION:** solo modelos locales hasta que el propietario decida otra cosa.
- **NEEDS_HUMAN:** permitir un proveedor en la nube para EVOLVE y BUILD (coste por uso y código
  fuera del equipo). Sin esa decisión, BUILD de una aplicación completa no se planifica.

### 9. Fuera de alcance

Construir imágenes Docker, escanear imágenes, DAST y desplegar en producción quedan fuera de
alcance. Todo ello exige acceso al daemon de Docker o red, lo que contradice ADR-0051. Para
reabrirlo hace falta una ADR propia y aprobación (**NEEDS_HUMAN**).

## Alternativas descartadas

- **Dominio `software_factory` con motor propio (prompt original):** triplica la orquestación y
  contradice su propia regla de «reuse before creating».
- **Esperar a que EAP termine M11:** retrasa un consumidor real que sirve para validar M4 y M6
  con un caso de uso concreto.
- **Que el modelo genere los hallazgos de AUDIT:** con 3B inventa vulnerabilidades y rutas.

## Consecuencias

- **Encaje en la ruta crítica de EAP.** La fase F1 (AUDIT) es la primera consumidora de M4 y M6 y va
  justo después de M6, antes de M3: es un flujo fijo de un solo agente.
- **Documentos del prompt que no se duplican:**
  - la auditoría es `docs/enterprise/TECHNICAL_AUDIT.md`;
  - el modelo de seguridad de la Fábrica se añade como sección al de EAP en F1;
  - el catálogo de agentes es la §3 de `SOFTWARE_FACTORY.md`.
- **Ramas antiguas** (`feat/software-factory-phase-2-3-design`,
  `feat/project-factory-templates-v2`, `feature/code-validation-*`): divergen mucho de `main` y
  reclaman la migración 0029. Entran en el triage de ADR-EAP-003; su contenido se porta a F3/F5 si
  sigue siendo válido, no se fusiona tal cual.
- **El criterio de aceptación del prompt** («SaaS completo de gestión de tareas») se sustituye por
  criterios medibles por fase en `SOFTWARE_FACTORY.md`. Volverá a evaluarse si se aprueban modelos
  en la nube.
