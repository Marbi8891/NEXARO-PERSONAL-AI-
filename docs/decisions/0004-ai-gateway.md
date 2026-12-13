# ADR-0004: AI Gateway con políticas, respaldo y registro de uso

- **Estado:** Aceptada (implementada y probada con dobles; Bedrock/SageMaker sin probar contra AWS real)
- **Fecha:** 2026-11-08

## Contexto
Los productos deben poder usar modelos locales (Ollama) y, en el futuro, de AWS sin conocer al
proveedor. Hay que limitar entrada/salida, controlar coste y evitar que datos salgan a la nube
por accidente.

## Opciones
- **A. Cada producto llama a su proveedor.** Sin capa; duplica límites, reintentos y registro.
- **B. Gateway único que implementa el contrato `ChatProvider`.** Políticas en un sitio.
- **C. Proxy tipo LiteLLM como servicio aparte.** Más funciones, otro componente que operar.

## Decisión
**B.** `Gateway` expone el mismo contrato que un proveedor, así los casos de uso no cambian.
Rutas ordenadas (`AI_PROVIDER_ORDER`) con respaldo. Política: tope de entrada y salida, timeout,
reintentos solo ante indisponibilidad, nube desactivada por defecto, presupuesto mensual para
proveedores de pago. Cada intento se registra en `model_usage` sin contenido de mensajes.

## Razón
Es la capa mínima que concentra las reglas sin añadir un servicio. C se reconsidera si hacen
falta decenas de proveedores.

## Trade-offs y límites
- Antes de cada invocación cloud se reserva el coste de forma transaccional en SQLite (`BEGIN
  IMMEDIATE`). Las reservas concurrentes se serializan y cuentan junto al gasto ya registrado.
  La reserva se liquida junto al evento de uso; los fallos y cancelaciones consumen el máximo
  reservado porque el proveedor pudo procesar la petición.
- Bedrock exige precios positivos por 1.000 tokens y reserva con una cota conservadora basada en
  el máximo de entrada/salida permitido por política, no en el tamaño medio del prompt. Si no se
  puede estimar el coste, la ruta cloud se deniega.
- SageMaker exige `SAGEMAKER_MAX_REQUEST_COST_USD`, un techo conservador por invocación que debe
  cubrir la tarifa real del endpoint/instancia y la duración máxima. Sin ese dato, la aplicación
  no arranca con SageMaker. El límite es una defensa de aplicación, no sustituye AWS Budgets ni
  límites de cuenta de AWS.
- Las reservas sin liquidar no caducan automáticamente: una caída después de invocar el proveedor
  puede haber generado coste. Deben reconciliarse manualmente antes de liberar importe.
- botocore no admite timeout por llamada: se fija al crear el cliente.
- `health()` de Bedrock/SageMaker solo valida configuración (una llamada real costaría dinero).
- SageMaker asume una API estilo OpenAI Chat (TGI/vLLM): **VERIFY** contra el endpoint real.
- La configuración por organización queda para la fase multiorganización.

## Consecuencias
Activar la nube exige `AI_ALLOW_CLOUD`, presupuesto, región y precios Bedrock o un máximo por
invocación SageMaker; si falta algo la aplicación no arranca. El gateway nunca salta a la nube como respaldo si la política la prohíbe.
