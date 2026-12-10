# ADR-0060: AI Council y aprendizaje multi-proveedor controlado

- **Estado:** Propuesta implementada como primera capa en `feat/nexaro-multi-ai-council-1.0`
- **Fecha:** 2026-12-10
- **Depende de:** ADR-0049 (Router), ADR-0057 (Learning Engine 1.0)

## Contexto

NEXARO ya dispone de un `ChatProvider` común y un gateway que compone proveedores configurados. Learning Engine 1.0 reordena candidatos aptos con LinUCB y recibe feedback explícito. Falta un mecanismo para consultar varios proveedores en una misma tarea y comparar sus resultados sin crear un segundo gateway.

## Decisión

Añadir `ai_gateway.council` como coordinador puro, inyectado desde la raíz de composición. Recibe miembros registrados que implementan el contrato `ChatProvider`, ejecuta consultas concurrentes con límites y devuelve resultados independientes. No elige ganador ni altera la política de enrutamiento.

La primera entrega:
- reutiliza `CompletionRequest`, `CompletionResult` y el protocolo `ChatProvider`;
- permite proveedores locales y cloud, pero bloquea los miembros cloud salvo autorización explícita en la llamada;
- elimina del contrato enviado los identificadores de usuario, organización, API key, experiencia, agente y proyecto;
- aplica timeout, concurrencia máxima, límite de salida y errores normalizados;
- no guarda prompts, respuestas ni resultados en la base de datos;
- no permite que una respuesta de otro modelo cambie instrucciones, permisos o configuración.

## Autonomía controlada

1. El Router filtra modelos instalados, disponibles y compatibles.
2. AI Council consulta únicamente los miembros que la raíz de composición le entrega.
3. Un evaluador independiente compara respuestas con una rúbrica versionada y verificaciones deterministas.
4. Learning Engine registra solo señales estructuradas y feedback permitido.
5. El entrenamiento de políticas puede automatizarse, pero la activación de una política, el fine-tuning, cambios de configuración, código o permisos requiere una aprobación administrativa explícita.
6. Toda política activa debe poder deshabilitarse y volver al Router base.

## Fuera de alcance de esta entrega

- No añade conectores ni credenciales de OpenAI, Gemini o DeepSeek.
- No activa llamadas cloud por defecto.
- No integra todavía AI Council en el chat ni en el Router.
- No añade persistencia de prompts/respuestas, embeddings, vector store ni entrenamiento de pesos.
- No modifica Rust, contratos compartidos ni migraciones.

## Seguridad y validación

Las respuestas de modelos externos se consideran datos no confiables. No pueden ejecutar herramientas ni cambiar políticas. Los secretos se resuelven fuera de este módulo. La siguiente fase debe añadir el registro de proveedores con allowlist, presupuesto cloud, consentimiento de datos, evaluación reproducible y pruebas de aislamiento antes de exponer AI Council al usuario.
