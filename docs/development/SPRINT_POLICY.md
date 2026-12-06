# Política de sprints de NEXARO AI

**Versión:** 1.0  
**Estado:** propuesta para revisión  
**Cadencia:** dos semanas naturales de trabajo  
**Responsable del producto y aprobación de cambios:** propietario del proyecto

## 1. Objetivo

Organizar el desarrollo en entregas pequeñas, verificables y con un resultado demostrable al final de cada sprint. El sprint no es una lista de commits: es un compromiso de alcance razonable y un conjunto de resultados aceptados.

## 2. Cadencia

Cada sprint dura dos semanas, de lunes a viernes, sin planificar trabajo de fin de semana.

- **Planificación (lunes, inicio):** revisar prioridades, capacidad, dependencias, riesgos y objetivo del sprint.
- **Seguimiento (diario o al reanudar trabajo):** actualizar estado, bloqueos y próximos pasos. No hace falta una reunión formal.
- **Revisión (último viernes):** demostrar los resultados, ejecutar las comprobaciones y registrar qué queda pendiente.
- **Retrospectiva (último viernes):** identificar como máximo tres cambios concretos para el siguiente ciclo.
- **Preparación del siguiente sprint:** trasladar solo trabajo pendiente que siga teniendo prioridad y dividir las tareas demasiado grandes.

Las fechas se fijan en la planificación. Si un festivo o una dependencia externa reduce la capacidad, se reduce el alcance; no se compensa añadiendo jornadas de fin de semana.

## 3. Priorización

Orden de prioridad:

1. Seguridad, privacidad, pérdida o corrupción de datos e incidencias que bloqueen el uso.
2. Fallos de CI, regresiones y deuda que impida entregar o desplegar con seguridad.
3. Objetivos del producto ya comprometidos y funcionalidades necesarias para una versión utilizable.
4. Mejoras técnicas y optimización respaldadas por mediciones.
5. Ideas nuevas y mejoras no comprometidas.

Cada elemento debe tener prioridad explícita: **P0** (incidente crítico), **P1** (bloquea un objetivo o implica riesgo alto), **P2** (importante, puede esperar al siguiente sprint) o **P3** (mejora opcional).

## 4. Capacidad y trabajo en curso

- Planificar como máximo el 80 % de la capacidad estimada. Reservar al menos el 20 % para revisión, mantenimiento, incidencias y trabajo no previsto.
- Mantener como máximo **dos elementos activos** a la vez en el flujo personal de desarrollo. Se puede revisar o desbloquear trabajo adicional, pero no abrir nuevas líneas de implementación si hay dos elementos activos.
- No estimar por horas ficticias ni usar velocidad como objetivo. Clasificar el tamaño como **S**, **M** o **L**. Un elemento L debe dividirse antes de entrar al sprint.
- No iniciar trabajo sin criterios de aceptación y dependencias identificadas.
- El trabajo no terminado no se declara completado. Se reevalúa y prioriza de nuevo; no se arrastra automáticamente.

## 5. Entrada y cambios de alcance

Un elemento está preparado para el sprint cuando tiene:
- problema u oportunidad descrita;
- resultado esperado y criterios de aceptación comprobables;
- alcance y exclusiones;
- dependencias, riesgos y requisitos de seguridad identificados;
- tamaño S/M y prioridad;
- responsable de validación.

Una vez iniciado el sprint, el objetivo se mantiene estable. Solo se admite trabajo no planificado para P0, vulnerabilidades, riesgo de pérdida de datos o un bloqueo que impida continuar. Si entra trabajo urgente, se retira o aplaza una cantidad equivalente de alcance y se registra el motivo.

Las nuevas ideas se anotan en el backlog; no interrumpen el sprint por defecto.

## 6. Definición de terminado (DoD)

Un elemento solo está **Done** cuando:
- cumple todos sus criterios de aceptación;
- el cambio está implementado en una rama y asociado a un issue o tarea;
- las pruebas relevantes pasan; los tests nuevos cubren el comportamiento añadido;
- lint, formato, tipos, build y CI aplicables están en verde;
- se revisan seguridad, permisos, secretos, privacidad y tratamiento de errores;
- documentación, configuración y migraciones se actualizan cuando corresponde;
- hay estrategia de rollback para cambios operativos o de datos;
- la PR ha sido revisada y aceptada por el propietario antes de fusionarse, cuando la fusión requiere su aprobación;
- el resultado está integrado en la rama objetivo. Una PR abierta no equivale a trabajo terminado.

No se habilita tráfico, despliegue o cambios en datos reales solo porque una rama compile. Requiere validación específica y autorización expresa cuando corresponda.

## 7. Reglas técnicas de NEXARO

- Mantener Python como ruta operativa predeterminada mientras una alternativa no demuestre paridad y beneficio.
- Usar Rust cuando el componente lo justifique por CPU, concurrencia, seguridad de memoria o control de recursos y las mediciones lo confirmen.
- Para una migración Python/Rust, exigir contrato versionado, fixtures compartidas, comparación diferencial de resultados, pruebas de errores y benchmarks reproducibles.
- Medir como mínimo latencia p50/p95, throughput, memoria y coste de serialización en cargas comparables.
- No declarar paridad basándose únicamente en tests de resultados esperados; debe ejecutarse la misma batería contra ambas implementaciones.
- No registrar prompts, secretos ni datos personales en telemetría.
- No activar funciones cloud, AWS, acceso remoto ni cambios de infraestructura con coste sin autorización expresa.

## 8. Estados del trabajo

Usar estos estados en issues y tablero:

**Backlog → Ready → In Progress → In Review → Done**

Estados auxiliares:
- **Blocked:** dependencia o decisión pendiente; indicar qué lo bloquea y quién puede resolverlo.
- **Deferred:** se ha aplazado con motivo.
- **Cancelled:** ya no aporta valor o ha sido sustituido; explicar por qué.

Una tarea no puede estar simultáneamente In Progress e In Review. Toda tarea bloqueada debe tener un siguiente paso concreto.

## 9. Métricas y revisión

Al cierre registrar:
- objetivo del sprint: alcanzado, parcial o no alcanzado;
- elementos terminados frente a comprometidos;
- trabajo no planificado y su causa;
- elementos arrastrados, bloqueados o cancelados;
- fallos/regresiones encontrados después de integrar;
- estado de CI y de seguridad;
- decisiones y acciones para el siguiente sprint.

No usar métricas individuales, commits, líneas de código ni velocidad para evaluar productividad. La métrica principal es el resultado aceptado y verificable.

## 10. Plantillas y registro

- Crear cada unidad de trabajo a partir de `.github/ISSUE_TEMPLATE/sprint-work-item.md`.
- Describir cada PR con `.github/pull_request_template.md`.
- Mantener el objetivo, fechas, alcance y cierre de cada ciclo en `docs/development/SPRINT_LOG.md`.
- Esta política se revisa cada seis sprints o antes si produce fricción o deja riesgos sin cubrir.
