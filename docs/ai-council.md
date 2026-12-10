# NEXARO AI Council 1.0

## Qué hace la primera entrega

`ai_gateway.council.CouncilEngine` permite consultar en paralelo varios objetos compatibles con `ChatProvider`. Devuelve una respuesta independiente por miembro y conserva los fallos parciales sin cancelar el resto del grupo.

Ejemplo conceptual:

```python
engine = CouncilEngine(timeout_seconds=45, max_parallel=3)
report = await engine.run(
    completion_request,
    [
        CouncilMember("local-coder", "ollama", "qwen2.5-coder:3b", ollama_provider),
        CouncilMember("cloud-reviewer", "bedrock", bedrock_model_id, bedrock_provider, cloud=True),
    ],
    allow_cloud=False,
)
```

El miembro cloud queda bloqueado mientras `allow_cloud=False`. El valor debe proceder de una política validada por el backend, nunca de un parámetro libre enviado por el navegador.

## Contrato de privacidad

Se transmite el contenido necesario para inferencia al proveedor elegido. Se eliminan los identificadores internos `user_id`, `organization_id`, `api_key_id`, `experience`, `agent` y `project_id`. No se registran ni persisten prompts o respuestas en este módulo.

La eliminación de metadatos no convierte el prompt en anónimo. Antes de usar un proveedor cloud, NEXARO debe aplicar la política de datos y el consentimiento correspondiente.

## Integración pendiente

La siguiente fase debe implementar el registro de proveedores y sus capacidades, enlazar el consentimiento de cloud, aplicar límites de presupuesto y crear un evaluador independiente. Después se podrá conectar AI Council al flujo de chat y alimentar Learning Engine con resultados evaluados, manteniendo el feedback de usuario como señal separada.

AI Council no elige automáticamente la mejor respuesta en esta versión. Devuelve evidencia para una evaluación posterior.
