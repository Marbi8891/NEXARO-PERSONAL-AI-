# ADR-0048: Respaldo inteligente de modelos y proveedores

- **Estado:** Propuesta
- **Fecha:** 2026-12-06
- **Ámbito:** AI Gateway, catálogo de modelos y políticas de ejecución

## Contexto

NEXARO ya dispone de rutas ordenadas en `AI_PROVIDER_ORDER`, cortacircuitos por proveedor, reintentos limitados, registro de cada intento y fallback antes de emitir contenido en streaming (ADR-0004 y ADR-0016). La cadena actual es estática y no expresa capacidades por modelo ni políticas de respaldo diferenciadas por organización.

La selección por tarea y el modelo fijado por conversación pertenecen al servicio/router. El gateway es el único responsable de ejecutar la ruta autorizada y aplicar la recuperación ante fallos de infraestructura.

## Decisión propuesta

Ampliar el gateway existente. No crear un segundo router ni un servicio de proxy independiente.

1. Mantener Python como plano de control y decisor de políticas. Rust no seleccionará proveedores ni concederá permisos.
2. Modelar cada candidato como una ruta con proveedor, modelo, prioridad, capacidades declaradas y clase de privacidad.
3. Construir una cadena de candidatos compatible con la tarea. Nunca sustituir un modelo por otro que no declare las capacidades requeridas.
4. Mantener el comportamiento de modelo explícito: no cambiarlo silenciosamente. La recuperación de una selección explícita debe ser opt-in y visible.
5. Conservar el modelo fijado por conversación cuando siga disponible. Si falla de forma recuperable, registrar el cambio y fijar el nuevo candidato mediante el mecanismo ya existente del servicio.
6. Aplicar circuit breaker, límites de reintentos, timeout y registro por intento. Los errores de política, autenticación, validación o contenido no deben generar reintentos indiscriminados.
7. El fallback de streaming solo es posible antes del primer fragmento visible. Después, se propaga el error con un evento estructurado; no se concatenan dos generaciones.
8. La nube permanece deshabilitada por defecto. Un respaldo cloud necesita permiso explícito, presupuesto, región, credenciales y una clase de datos autorizada para ese proveedor.
9. El aislamiento por organización se aplica antes de elegir cada candidato. Ningún backup puede eludir límites, claves, permisos, presupuesto o residencia de datos.
10. Registrar proveedor/modelo elegido, motivo de fallback, latencia, resultado, request ID y organización; nunca prompts, respuestas ni secretos.

## Catálogo y perfiles iniciales

Perfiles sugeridos para validar, no rutas de producción garantizadas:

- General: `qwen2.5:3b` → `llama3.2:3b` → `gemma3:4b`.
- Coding: `qwen2.5-coder:3b` → otro modelo de código declarado e instalado.
- Writing/reasoning: candidatos generales declarados con esas capacidades.
- Cloud: Bedrock/SageMaker solo mediante política explícita y configuración completa.

El catálogo debe consultar disponibilidad real del proveedor y validar modelos instalados. Las capacidades no se infieren solo del nombre: se declaran en catálogo y se pueden respaldar con evaluaciones.

## Estados de fallo

- Recuperables: proveedor no disponible, conexión rechazada, timeout de transporte antes de emitir salida, HTTP 429/5xx cuando la semántica del proveedor permite reintento.
- No recuperables por defecto: autenticación/autorización, presupuesto excedido, política de datos, solicitud inválida, modelo explícito no disponible, errores de contenido y restricciones de seguridad.
- Respuesta inválida o vacía: tratar como error solo si el contrato del proveedor permite identificarla sin ambigüedad; registrar causa y no repetir operaciones con efectos laterales.

## Implementación por hitos

- M1: inventario/catálogo tipado, configuración de cadenas y validación de capacidades.
- M2: selección de fallback compatible y trazabilidad por intento en complete/stream.
- M3: política por organización, presupuesto, privacidad y controles de cloud.
- M4: pruebas de resiliencia, streaming, aislamiento, recuperación y evaluación comparativa.

## Criterios de aceptación

- El backup nunca se ejecuta si no está autorizado por política.
- Ningún cambio de proveedor/modelo se produce para una selección explícita sin opt-in.
- Un fallo antes del primer token permite fallback; después no concatena respuestas.
- El gateway registra cada candidato intentado sin registrar contenido.
- Un modelo alternativo es compatible con la tarea y límites de contexto/salida.
- Circuit breakers independientes y recuperación con sonda.
- Tests deterministas de timeout, 429/5xx, autenticación, budget, cloud-disabled, modelo ausente, stream parcial y concurrencia.
- CI, ruff, mypy y cobertura requeridos pasan.
- No hay cambios en despliegue o datos persistentes sin revisión separada.

## Riesgos y límites

- Una alternativa local puede exigir cargar otro modelo y aumentar TTFT/RAM. La prioridad de fallback no implica que convenga mantener varios modelos cargados.
- Los proveedores no comparten necesariamente parámetros, contexto, herramientas ni formato de salida.
- Los costes concurrentes pueden exceder el límite si la reserva presupuestaria no es atómica.
- El estado en memoria de breakers y modelos fijados no se comparte entre procesos. Una futura ejecución multi-worker requiere almacenamiento compartido o coordinación distribuida.
- Bedrock y SageMaker están implementados en código, pero su funcionamiento real contra AWS no está acreditado por esta ADR.

## Consecuencias

Se amplía el gateway existente sin sustituir el router de tareas ni activar cloud. Los perfiles de respaldo pasan a ser declarativos, visibles y probables mediante tests. La implementación debe permanecer en rama y PR hasta completar validación y revisión.
