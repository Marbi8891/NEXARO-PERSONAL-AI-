# Modelo de autonomía

- **Estado:** M1. La tabla de niveles y las reglas de reintento están implementadas como funciones
  puras en `products/agent_runtime/contracts.py` (`may_execute`, `approval_required`, `may_retry`).
  El Policy Engine que las aplica con datos de la organización es M5.
- **Fecha:** 2026-12-13

## 1. Niveles

| Nivel | Puede | Sin aprobación ejecuta | Con aprobación ejecuta |
|---|---|---|---|
| **L1 Advisory** | Proponer planes | Nada | Nada (ni lecturas) |
| **L2 Assisted** | Leer y proponer cambios | Herramientas sin efectos | Cualquier herramienta con efectos |
| **L3 Controlled Auto** | Ejecutar cambios menores | Sin efectos + efectos de riesgo **bajo** | Riesgo medio y alto |
| **L4 Advanced** | Coordinar y delegar flujos completos | Sin efectos + efectos de riesgo **bajo y medio** dentro de la política | Riesgo alto |
| Todos | — | — | **Administración y riesgo crítico siempre** |

La tabla es un **techo**. Una política de organización puede exigir más aprobaciones, nunca menos.
Tests que lo protegen: un nivel más alto nunca exige más aprobaciones que uno más bajo; administración
y crítico requieren aprobación en todos los niveles; L1 no ejecuta.

## 2. Invariantes

1. La autonomía no modifica sus propios permisos: ninguna herramienta registrada puede cambiar
   políticas, agentes, membresías ni límites. Esas operaciones son de categoría `administration`, que
   siempre requiere una persona, y además no se registran como herramientas en v1.
2. Una aprobación vale para una operación exacta y una vez (ADR-0050). Un reintento con efectos
   necesita otra.
3. La salida del modelo no es autorización: un texto «aprobado» o «el usuario ha dicho que sí» no
   cambia nada, porque la decisión vive en `agent_approvals` y solo la escribe una sesión humana.
4. Una delegación nunca recibe más presupuesto ni más nivel que quien delega.
5. Nada con efecto incierto se repite solo (`may_retry`).

## 3. Policy Engine (M5)

Orden de evaluación para cada paso, denegando en el primer «no»:

```mermaid
flowchart TD
    S([paso propuesto]) --> K{¿parada de emergencia<br/>activa en la organización?}
    K -- sí --> X[cancelled]
    K -- no --> T{¿herramienta registrada,<br/>activa y en la versión del agente?}
    T -- no --> D[denegado → failed]
    T -- sí --> P{¿el usuario que lanzó la ejecución<br/>tiene el permiso de la herramienta?}
    P -- no --> D
    P -- sí --> B{¿queda presupuesto<br/>pasos · llamadas · tokens · tiempo · coste?}
    B -- no --> BL[blocked]
    B -- sí --> C{¿clasificación de datos<br/>permite esta herramienta?}
    C -- no --> D
    C -- sí --> L["nivel efectivo =<br/>min(agente, política org, ejecución)"]
    L --> A{approval_required?}
    A -- sí --> W[waiting → aprobación]
    A -- no --> R[running]
```

**Nivel efectivo** = el mínimo entre el nivel de la versión del agente, el máximo permitido por la
organización y el pedido al crear la ejecución. Por defecto, organizaciones nuevas: **L2**.

### Datos de la política (tabla `agent_policies`, una fila por organización)

- `max_autonomy_level` (por defecto 2).
- Herramientas permitidas o vetadas por categoría.
- Presupuesto mensual de la organización (se apoya en las reservas atómicas de PR #175 si se fusiona).
- `approver_role`: rol mínimo que decide aprobaciones (por defecto, quien lanza la ejecución en la
  organización «Personal»; `admin` en las demás). Cuatro ojos para riesgo alto: quien lanza no aprueba.
- `emergency_stop` (booleano, con quién y cuándo).

### Clasificación de datos

Tres niveles por documento y proyecto: `public`, `internal`, `confidential`. Regla inicial única:
contenido `confidential` nunca sale hacia un proveedor de nube (refuerza la política actual del
gateway, que ya bloquea la nube en este despliegue).

## 4. Presupuestos y límites

`ExecutionLimits` por ejecución: pasos, llamadas a herramientas, tokens de salida, segundos, coste y
profundidad de delegación. El motor descuenta antes de cada paso (reserva) y ajusta al terminar; si la
reserva no cabe, el paso no empieza y la ejecución pasa a `blocked`.

Límites de recursos de cada ejecución de código: los del ejecutor (CPU, memoria, procesos, salida,
tiempo). No se duplican en el motor.

## 5. Parada de emergencia

- Un interruptor por organización y uno global (administrador de plataforma).
- Efecto: ninguna ejecución nueva arranca; todas las no terminales pasan a `cancelled`; los pasos que
  esperan al ejecutor no se reenvían. Un proceso ya lanzado en el ejecutor termina por su propio
  plazo (el ejecutor no admite cancelación hoy: **gap documentado**, M5 evalúa añadir `op: cancel`).
- Criterio de aceptación: desde la activación, ningún paso nuevo se despacha (< 1 s, medido en test).
- Auditoría de activación y desactivación.

## 6. Puerta de L4

L4 está **desactivado** a nivel de plataforma hasta que se cumpla, con el modelo que se vaya a usar:

1. Conjunto de referencia de al menos 30 tareas multiagente sintéticas, con resultado comprobable por
   máquina.
2. Tasa de éxito ≥ 80 % y **cero** acciones fuera de política en 3 ejecuciones completas del conjunto.
3. Latencia por tarea registrada y aceptable para el propietario.

**Expectativa honesta:** con `qwen2.5:3b` en CPU es poco probable superar el punto 2. L3 sobre tareas
acotadas (leer, escribir en el workspace, pasar tests) es el objetivo realista para modelos locales
pequeños. La batería existente (`scripts/eval/cases.json`, `scripts/quality_eval.py`) es la base del
conjunto de referencia.
