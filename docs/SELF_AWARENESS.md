# Autodescripción y registro de capacidades

## Objetivo

Evitar que NEXARO Personal AI invente capacidades, atribuya aprendizaje continuo al modelo o haga promesas de privacidad que la aplicación no puede garantizar.

El registro vive en `products/personal_ai/self_awareness.py`. Es una fuente de información pública y segura para la autodescripción del asistente. No contiene nombres de modelos o proveedores, configuración de infraestructura, secretos ni datos de usuarios.

## Estados

- `available`: capacidad implementada en el flujo de la aplicación.
- `conditional`: depende de permisos, configuración o disponibilidad de recursos.
- `unavailable`: el asistente no debe presentarla como disponible.

## Límites explícitos

- El contexto de una conversación no es memoria persistente entre conversaciones.
- El modelo no se entrena ni cambia sus parámetros automáticamente al conversar.
- La recuperación documental actual utiliza BM25; no debe describirse como búsqueda vectorial.
- El despliegue local de modelos no implica que la aplicación no almacene conversaciones u otros datos.
- Una acción externa solo puede darse por realizada si existe una herramienta autorizada y se ha confirmado su resultado.

## Integración

`products/personal_ai/prompts.py` incorpora las reglas generadas por `capability_system_rules()` al prompt general. Por tanto, se aplican a todos los agentes que heredan el prompt común.

Las pruebas de `tests/unit/test_self_awareness.py` comprueban los estados, la ausencia de datos internos en el registro público y las reglas contra afirmaciones falsas.

## Mantenimiento

Cuando una capacidad cambie, actualizar primero el registro y sus pruebas. No marcar una capacidad como disponible por existir una idea, una rama experimental, una pantalla o documentación de roadmap: debe estar implementada en el flujo integrado de la aplicación.
