# NEXARO Self-Awareness

## Registro de capacidades

El módulo `products/personal_ai/self_awareness.py` mantiene las afirmaciones que NEXARO puede hacer sobre sí mismo. Cada capacidad tiene uno de estos estados:

- `available`: implementada en la aplicación.
- `conditional`: depende de permisos, configuración o recursos disponibles.
- `unavailable`: no debe anunciarse como función disponible.

El registro evita atribuir aprendizaje continuo, memoria persistente o acciones externas que no estén integradas.

## Panel de capacidades

La vista `/#/capabilities` consume el endpoint autenticado `GET /api/capabilities`. Está disponible desde el catálogo **Experiencias → Capacidades**.

El endpoint devuelve:
- Identidad pública de NEXARO.
- Registro de capacidades y sus estados.
- Catálogo de agentes integrados y herramientas declaradas.
- Recuento por estado.

La vista consulta además `GET /api/health` para mostrar el estado del servicio de IA en ese momento. No expone nombres de modelos, proveedores, rutas internas, secretos ni datos de usuarios.

## Límites de interpretación

El panel refleja el registro funcional y una comprobación puntual de salud. No constituye una auditoría de seguridad, no verifica cada permiso de cada usuario y no garantiza disponibilidad futura. La consulta documental permanece condicional porque depende de la herramienta y del permiso de organización.

## Pruebas

- Unitarias: estados, contenido público y reglas del prompt.
- Integración: autenticación requerida, estructura de respuesta, agentes integrados y ausencia de datos internos.

Actualizar el registro y sus pruebas cuando cambie el comportamiento real. No marcar como disponible una función que solo exista en una hoja de ruta, interfaz o rama experimental.
