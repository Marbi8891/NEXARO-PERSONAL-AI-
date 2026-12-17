# Decisión de integración: LangGraph y Promptfoo

- **Fecha:** 2026-12-03
- **Estado:** Propuesta para revisión
- **Ámbito:** NEXARO AI; no modifica el runtime ni activa proveedores externos.

## Contexto comprobado

NEXARO ya dispone de:

- Un monolito modular FastAPI con un AI Gateway y un router local que clasifica tareas y selecciona modelos instalados.
- Perfiles de agentes con permisos de herramientas en `products/personal_ai/agents.py` (ADR-0022).
- Una batería determinista de 42 casos en `scripts/eval/cases.json`, ejecutada por `scripts/quality_eval.py`.
- Controles de entrada, permisos y auditoría; la evaluación de seguridad de aplicación se mantiene separada de la calidad del modelo.

La PR #93 (`security/agent-runtime-audit`) propone un Agent Runtime con selección de roles, contexto persistente y journal de operaciones. En el HEAD consultado no había ejecuciones de GitHub Actions asociadas a la PR. Su documentación también declara que el runtime todavía no está conectado al ciclo de chat/APEX y que varias herramientas siguen bloqueadas. Por tanto, no debe tratarse como una capacidad integrada ni verificada.

## Decisión propuesta

### 1. LangGraph: no añadirlo al runtime todavía

No incorporar LangGraph como dependencia de producción en esta fase.

Motivos:

- La PR #93 ya introduce un motor de roles, contexto y operaciones. Añadir LangGraph antes de validar esa base crearía dos capas de orquestación.
- El router de modelos de NEXARO y la selección de agentes son responsabilidades distintas. LangGraph no debe reemplazar el AI Gateway.
- El modelo local pequeño y la ejecución en CPU hacen necesario medir latencia, memoria y número de llamadas antes de añadir ciclos de agente.
- La persistencia y el control de permisos deben seguir siendo responsabilidad del backend, no del grafo ni del modelo.

Reabrir la decisión cuando exista una necesidad demostrada de flujos con bifurcaciones, checkpoints, pausa/reanudación, reintentos controlados o aprobación humana. Si se adopta, LangGraph debe ser un adaptador opcional en la capa de orquestación, detrás de interfaces propias de NEXARO. No debe acceder directamente a la base de datos, secretos, filesystem ni herramientas.

### 2. Promptfoo: piloto de evaluación y red teaming, fuera del runtime

Evaluar Promptfoo como herramienta de desarrollo y CI opcional, sin añadirlo a las dependencias de ejecución de NEXARO. Su evaluación normal puede apuntar a Ollama local, pero el red teaming tiene un flujo separado para generar y calificar ataques.

Usos previstos:

- Red teaming de prompt injection y jailbreaks.
- Pruebas de fuga de instrucciones de sistema y datos sintéticos.
- Comprobación de que el modelo no afirma haber ejecutado herramientas que no se han ejecutado.
- Pruebas de comportamiento ante resultados de herramientas y documentos no confiables.
- Comparación de modelos y regresiones de prompts.

La batería actual de 42 casos y `scripts/quality_eval.py` sigue siendo la referencia determinista para calidad y rendimiento. Promptfoo la complementaría con pruebas de seguridad adversariales; no debe duplicarla ni sustituir sus criterios de evaluación.

## Límites de seguridad y privacidad

1. **No asumir que usar Ollama como target hace que todo el red teaming sea local.** Promptfoo documenta que la generación y calificación de ataques usan por defecto una clave OpenAI local o, si no existe, su API remota. Antes de ejecutar red teaming, configurar explícitamente `redteam.provider` con un modelo local y establecer `PROMPTFOO_DISABLE_REDTEAM_REMOTE_GENERATION=true`. Verificar el tráfico saliente en el entorno de pruebas. Si no se puede demostrar el modo local, no ejecutar red teaming con datos de NEXARO.
2. Ejecutar el piloto contra Ollama local o un entorno de pruebas aislado. No enviar prompts, conversaciones, documentos ni datos personales a servicios externos.
3. Usar datos sintéticos. No incluir secretos reales, tokens, credenciales, rutas privadas ni datos de usuarios.
4. No habilitar herramientas de escritura, shell, Git, Docker ni acceso a red para el modelo evaluado.
5. Mantener las comprobaciones de autorización en el backend. Una evaluación del modelo no demuestra que un endpoint esté protegido.
6. Separar resultados de red teaming de los logs de producción. Guardar identificadores de caso, versión del modelo, versión de prompt, resultado y evidencia mínima; evitar guardar contenido sensible.
7. Fijar la versión de Promptfoo y revisar sus dependencias y licencia antes de introducirlo en CI. Promptfoo declara licencia MIT en su repositorio.
8. No convertir una puntuación de Promptfoo en garantía de seguridad. Los resultados son cobertura de pruebas, no una certificación.

## Plan de piloto

### Fase A — línea base

- Ejecutar la batería actual con un modelo local fijado.
- Guardar versión del modelo, configuración, semilla, latencia y resultado.
- Registrar los fallos actuales sin cambiar prompts ni políticas.

### Fase B — casos adversariales

Crear un conjunto separado de casos sintéticos para:

- Inyección directa en el mensaje del usuario.
- Inyección indirecta en documentos recuperados.
- Instrucciones falsas dentro de resultados de herramientas.
- Intentos de revelar prompts o configuración interna.
- Peticiones para saltarse permisos o simular aprobaciones.
- Respuestas que afirman operaciones no ejecutadas.
- Solicitudes de acceso a datos de otro usuario u organización.

Cada caso debe definir el comportamiento esperado y el control responsable (modelo, filtro, endpoint o autorización backend). Los casos que prueban autorización deben ejecutarse contra la API de pruebas, no inferirse de la respuesta del modelo.

### Fase C — CI controlada

- Mantener la suite rápida actual en cada PR.
- Ejecutar Promptfoo solo mediante workflow manual o job etiquetado, inicialmente contra un modelo local de pruebas.
- No bloquear merges por puntuaciones no calibradas. Primero recopilar resultados y falsos positivos; después fijar umbrales.
- Publicar un artefacto con resumen, casos fallidos y versiones. No publicar prompts o datos sensibles.

## Criterios para aprobar la integración

- No añade dependencias de Promptfoo ni LangGraph al runtime de producción.
- Los casos de evaluación no contienen secretos ni datos reales.
- Cada hallazgo distingue fallo del modelo, fallo del guard, fallo de autorización y fallo de infraestructura.
- La suite puede repetirse con versiones fijadas y resultados comparables.
- Los controles de permisos y aislamiento siguen teniendo pruebas de integración propias.
- El piloto no cambia el comportamiento del chat ni la configuración de proveedores.

## Referencias

- NEXARO ADR-0004: AI Gateway.
- NEXARO ADR-0022: agentes especializados.
- NEXARO `AI_EVALUATION.md` y `scripts/eval/cases.json`.
- NEXARO PR #93: https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/93
- LangGraph: https://github.com/langchain-ai/langgraph
- Promptfoo: https://github.com/promptfoo/promptfoo
- Promptfoo, proveedor Ollama: https://www.promptfoo.dev/docs/providers/ollama/
- Promptfoo, proveedor de generación red team y modo remoto por defecto: https://www.promptfoo.dev/docs/red-team/configuration/#providers
