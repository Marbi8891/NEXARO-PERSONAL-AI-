# Modelo de seguridad

- **Estado:** M1. Los controles marcados «existe» están en `main` (`3408380`) y tienen tests; el resto
  es diseño para M5–M9.
- **Fecha:** 2026-12-13

## 1. Activos

| Activo | Por qué importa |
|---|---|
| Datos de cada organización (documentos, conversaciones, proyectos, workspaces) | Fuga entre tenants = fallo crítico |
| Decisiones de aprobación | Si se falsifican, un agente actúa sin control humano |
| Credenciales (sesiones, claves de API, TOTP, SMTP, nube) | Escalada a otra cuenta o a la infraestructura |
| Host y contenedores | El ejecutor corre código no confiable |
| Presupuesto de nube | Gasto no autorizado |
| Auditoría | Sin ella no hay trazabilidad |

## 2. Fronteras de confianza

```mermaid
flowchart LR
    U(["Navegador<br/>(sesión + Origin)"]) -->|HTTPS por Tailscale| B
    K(["Cliente API<br/>(clave con scopes)"]) --> B
    subgraph B["backend · uid 10001 · read-only · sin capacidades"]
        AUTHZ["IAM · RBAC org · políticas"]
        ENG["motor de agentes"]
    end
    ENG -->|"texto NO confiable en ambos sentidos"| M[("Modelo · Ollama")]
    ENG -->|"argv construido por el servidor"| X
    subgraph X["executor · uid 10002 · sin red · Landlock"]
        W[("workspace del proyecto")]
    end
    ENG -->|"herramientas registradas"| T["documentos · memoria · MCP local"]
    T -->|"salida NO confiable"| ENG
```

Lo que cruza hacia el modelo y lo que vuelve de él, de documentos o de herramientas, es **dato**, nunca
instrucción ni autorización.

## 3. Amenazas y controles

| Amenaza | Control | Estado |
|---|---|---|
| Un usuario accede a datos de otra organización | Membresía activa + permiso por ruta (`require_permission`); 404 a no miembros; FK compuestas `(id, organization_id)`; RLS en el esquema PostgreSQL | Existe |
| Ejecución de agentes sin aislamiento de organización | `organization_id` en ejecuciones, pasos, mensajes, aprobaciones y auditoría; tests de aislamiento por tabla nueva | M4–M9 |
| Aprobación falsificada o reutilizada | Digest de la operación exacta, consumo atómico de un solo uso, triggers (ADR-0050) | Existe |
| Auto-aprobación en organizaciones con varios miembros | `approver_role` y cuatro ojos para riesgo alto (AUTONOMY_MODEL §3) | M5 |
| El modelo «decide» que algo está aprobado | No hay ruta por la que el texto del modelo escriba en `agent_approvals` | Existe (por diseño) y se prueba en M5 |
| Prompt injection directa | SENTINEL (`nexaro_core/security/prompt_injection.py`): reglas deterministas en entrada y salida | Existe |
| Prompt injection indirecta (documentos, salida de herramientas, mensajes de otro agente) | Delimitación como datos no confiables; validación de salida contra `output_schema`; las herramientas disponibles no dependen del texto; techo de autonomía | M6 |
| Un agente amplía sus permisos | Herramientas de la versión ⊆ agente base ⊆ registro; administración nunca registrada como herramienta en v1 | Parcial (existe ⊆ base); M2/M6 |
| Escape del sandbox | Contenedor sin red, uid propio, raíz read-only, `cap_drop: ALL`, Landlock por ejecución, rlimits, atestación sin modo degradado | Existe |
| Path traversal en workspaces | Rutas por `sha256`, recorrido con `O_NOFOLLOW` y `dir_fd`, sin `resolve()` | Existe |
| SSRF desde herramientas que leen URLs | Resolución a IP pública fijada, sin redirecciones, límites de bytes y tiempo (`career/fetch.py`): toda herramienta de red lo reutiliza | Existe; reutilizar en M6 |
| Servidor MCP malicioso | Solo stdio local en v1; cada herramienta registrada desactivada y clasificada por una persona; misma política | M6 |
| Agotamiento de recursos | Límites de chat por usuario y globales, cuotas de workspace, `ExecutionLimits`, ejecutor serial | Existe + M4/M5 |
| Gasto de nube | Nube desactivada en compose; presupuesto mensual en el gateway; reservas atómicas (PR #175) | Existe + PR |
| Secretos en logs | `redact` en logs JSON y en `details` de auditoría; nunca prompts ni salidas completas | Existe; ampliar a pasos y mensajes |
| Sesión robada | Cookies, reautenticación reciente, MFA obligatoria para administradores, passkeys | Existe (ADR-0056) |
| CSRF | Validación de `Origin` + CSP estricta (ADR-0040) | Existe |
| Manipulación de la auditoría | Solo anexado con triggers; sin `organization_id` hoy | Existe; columna en M9 |

## 4. Contenido no confiable en el contexto del modelo

1. Todo resultado de herramienta, documento, recuerdo o mensaje de otro agente se inserta entre
   delimitadores con su origen y la indicación de que es dato.
2. Antes de insertarlo, SENTINEL lo inspecciona; un `block` lo sustituye por un aviso y se audita.
3. Nada de lo insertado puede cambiar: herramientas disponibles, nivel de autonomía, presupuesto,
   destinatario de mensajes. Esas decisiones se toman con datos de la base, no con el texto.
4. Una herramienta que devuelve más de lo declarado en `output_schema` falla.

Ninguna de estas medidas «resuelve» la prompt injection; reducen su alcance. La garantía real es que,
aunque el modelo sea manipulado, solo puede proponer operaciones que la política y las aprobaciones
siguen filtrando.

## 5. Registro y privacidad

- Auditoría: actor, acción, resultado, organización, objetivo, digest de operación. Sin parámetros
  sensibles, sin prompts, sin salidas.
- Pasos: tamaño y digest del resultado; el contenido solo en `agent_messages` (≤ 32 KiB) dentro de la
  organización.
- Métricas: contadores y latencias; etiquetas sin datos de usuario.

## 6. Requisitos del prompt de partida y su respuesta

| Requisito | Respuesta |
|---|---|
| Aislamiento multitenant | Existe en módulos de organización; se extiende al runtime de agentes |
| RBAC por organización | Existe; se añaden permisos `agent_runs:*` y `agent_policies:manage` |
| MFA, sesiones | Existe (ADR-0056) |
| Secret management | Variables de entorno sin valores por defecto (test de compose); clave TOTP en `/data`. Un gestor de secretos dedicado no aporta en un nodo: aplazado |
| Rate limiting distribuido | Fuera de alcance hasta multiinstancia (ADR-EAP-001) |
| Aislamiento de ejecución, límites | Existe (ejecutor) |
| Control de acceso a documentos | Existe (`documents:read` por organización) |
| Aprobación ligada a la operación exacta | Existe; se conserva sin cambios de semántica |
