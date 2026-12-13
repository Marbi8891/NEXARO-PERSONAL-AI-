# NEXARO Enterprise Agent Platform — Arquitectura

- **Estado:** M1, propuesta. Nada de este documento está implementado salvo lo marcado como «existe».
- **Fecha:** 2026-12-13
- **Base:** `main` en `3408380` (auditoría: [TECHNICAL_AUDIT.md](TECHNICAL_AUDIT.md))
- **Decisiones:** [ADR-EAP-001](../decisions/ADR-EAP-001-persistence.md) (persistencia, aceptada),
  [ADR-EAP-002](../decisions/ADR-EAP-002-agent-execution-model.md) (modelo de ejecución),
  [ADR-EAP-003](../decisions/ADR-EAP-003-migration-and-adr-numbering.md) (numeración)

## 1. Qué se construye y qué no

**Se construye:** una capa de agentes con varios agentes que colaboran, sobre el monolito modular
actual, con aislamiento por organización, aprobaciones ligadas a la operación exacta, presupuestos y
trazabilidad completa.

**No se construye en esta línea:** microservicios, broker de mensajes, LangGraph, un segundo sistema de
permisos, un framework de frontend, despliegue multinodo (aplazado por ADR-EAP-001).

**ASSUMPTION:** «Enterprise» significa arquitectura de nivel empresarial (tenant, RBAC, auditoría,
gobierno de la autonomía) sobre un nodo; no un SaaS comercial alojado. Si el objetivo es venderlo como
servicio alojado, ADR-EAP-001 se reabre y el roadmap cambia en M10.

## 2. Principios

1. **Evolución:** cada módulo nuevo envuelve lo que existe (aprobaciones, ejecutor, gateway, IAM,
   auditoría) en vez de sustituirlo.
2. **El modelo propone, el servidor decide.** Ninguna salida de un modelo autoriza nada.
3. **Denegar por defecto.** Herramienta no registrada, permiso ausente o política no encontrada → no.
4. **Organización en cada fila.** Toda tabla nueva lleva `organization_id NOT NULL` y claves foráneas
   compuestas (ADR-0005).
5. **Sin contenido en registros.** Auditoría y métricas guardan identificadores, digests y tamaños.
6. **Complejidad ganada.** Un proceso, una base de datos, un bucle de ejecución, hasta que una medición
   diga otra cosa.

## 3. Vista lógica

```mermaid
flowchart TB
    subgraph UI["Frontend — HTML/CSS/ES Modules (existe)"]
        CC["Command Center<br/>control.js · agents.js · vistas nuevas"]
    end

    subgraph API["FastAPI — apps/api/nexaro_api (existe)"]
        AUTH["deps: sesión · Origin · RBAC org · scopes"]
        RA["routers/agents · org_agents (existe)"]
        RR["routers/agent_runs (nuevo, M4)"]
        RX["routers/agent_approvals · agent_executions (existe)"]
    end

    subgraph RT["products/agent_runtime"]
        C["contracts.py (M1)"]
        REG["registry (M2)"]
        ENG["engine: ejecuciones, pasos, arrendamientos (M4)"]
        ORC["orchestrator (M3)"]
        POL["policy (M5)"]
        TL["tools + adaptador MCP (M6)"]
        SUP["supervisor (M7)"]
        APR["approvals (existe, M2 APEX)"]
        OPS["operations (existe)"]
    end

    subgraph PK["packages (existe)"]
        GW["ai_gateway: router · breaker · fallback · presupuesto"]
        IAM["identity · organizations"]
        AUD["audit (append-only)"]
        OBS["observability"]
        DB[("SQLite WAL<br/>migraciones dobles SQLite/PostgreSQL")]
    end

    EX[["executor (existe)<br/>sin red · uid 10002 · Landlock"]]
    OL[("Ollama local")]

    CC --> AUTH --> RA & RR & RX
    RR --> ENG --> ORC
    ORC --> REG & POL & SUP & GW
    ENG --> TL --> POL
    POL -->|"riesgo sobre el techo del nivel"| APR
    TL --> OPS -->|"socket Unix"| EX
    GW --> OL
    ENG & REG & APR --> DB
    ENG & POL & APR --> AUD
    ENG & GW --> OBS
    C -. "tipos" .- REG & ENG & ORC & POL & TL & SUP
```

## 4. Responsabilidades por tecnología

| Capa | Responsable de | No hace |
|---|---|---|
| Python / FastAPI | API, identidad, políticas, orquestación, persistencia, auditoría | Ejecutar código de proyectos (lo hace el ejecutor) |
| `agent_runtime` | Estados, pasos, mensajes, decisiones de autonomía | Hablar con proveedores de IA directamente (pasa por el gateway) |
| AI Gateway | Selección de modelo, proveedores, breaker, fallback, presupuesto de nube | Decidir permisos de herramientas |
| Ejecutor (contenedor) | Ejecutar `argv` construidos por el servidor dentro del sandbox | Decidir qué se ejecuta |
| Rust | Router y breaker como implementaciones verificadas por paridad; futuro: componentes deterministas medidos | Conceder permisos, elegir tenant, saltar aprobaciones |
| Ollama | Inferencia local | Recibir secretos o datos de otra organización |
| Docker Compose | Aislamiento de servicios y privilegios | — |

## 5. Modelo de datos

Existen hoy: `organizations`, `memberships`, `agents`, `user_agents`, `agent_runs`, `tasks`,
`agent_approvals`, `audit_events`, `model_usage`. M2–M5 añaden o amplían lo marcado.

```mermaid
erDiagram
    organizations ||--o{ agents : "tiene"
    organizations ||--o{ agent_runs : "aísla"
    agents ||--o{ agent_versions : "M2: versiones inmutables"
    agents ||--o{ agent_runs : "ejecuta (o builtin_agent)"
    agent_runs ||--o{ agent_runs : "parent_run_id (delegación)"
    agent_runs ||--o{ agent_run_steps : "M4"
    agent_runs ||--o{ agent_messages : "M4, solo anexado"
    agent_runs ||--o{ tasks : "crea tareas de personas (existe)"
    agent_run_steps |o--o| agent_approvals : "M5: run_step_id"
    organizations ||--o{ agent_policies : "M5"
    organizations ||--o{ tools_enabled : "M6"
```

Todas las relaciones dentro de una organización usan clave foránea compuesta `(id, organization_id)`.

## 6. Topología de despliegue

| Hoy (existe) | Objetivo de esta línea | Fuera de alcance (ADR-EAP-001) |
|---|---|---|
| Un nodo con Docker Compose: `backend`, `executor` (perfil `agents`), `controller` (perfil `control`), Ollama | El mismo nodo; el motor de agentes corre dentro de `backend` | Réplicas del backend, PostgreSQL en ejecución, rate limit distribuido |

El ejecutor sigue atendiendo una petición cada vez. Si las mediciones de M10 muestran cola, se añade un
pool acotado; no antes.

## 7. Relación con otros documentos

- **ADR-APEX-OS-001** (PR #120, propuesta): compatible. Este plan es su plano de control en Python;
  no incluye la distribución Linux ni los nodos remotos.
- **NEXARO MEMORY** (PR #157, propuesta): la memoria de agentes llega como herramienta de lectura
  registrada en M6, con el ámbito y las reglas de ese documento. No se crea otro almacén.
- **ADR-0046 LangGraph** (rama sin PR identificada): coincide en no añadir LangGraph ahora. Se reabre
  solo con una necesidad medida que el motor de M4 no cubra.

## 8. Documentos

| Documento | Contenido |
|---|---|
| [TECHNICAL_AUDIT.md](TECHNICAL_AUDIT.md) | Estado real (M0) |
| [AGENT_PLATFORM_DESIGN.md](AGENT_PLATFORM_DESIGN.md) | Registro, motor, orquestador, herramientas, supervisor, mensajes |
| [AUTONOMY_MODEL.md](AUTONOMY_MODEL.md) | Niveles L1–L4, políticas, presupuestos, parada de emergencia |
| [SECURITY_MODEL.md](SECURITY_MODEL.md) | Amenazas, fronteras de confianza, controles |
| [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md) | M1–M11 con criterios de aceptación |
| [PR_TRIAGE.md](PR_TRIAGE.md) | 81 PR abiertas a 2026-12-13, orden de integración y numeración |
