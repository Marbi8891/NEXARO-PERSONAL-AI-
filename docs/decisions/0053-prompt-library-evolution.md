# ADR-0053: Evolución de Prompt Library: packs, workflows y evaluación

- **Estado:** Propuesta
- **Fecha:** 2026-12-13
- **Relacionado:** ADR-0025 (biblioteca de prompts), ADR-0022 (agentes especializados), ADR-0024 (agentes de organización), ADR-0032 (experiencias y orquestación), ADR-0050 (aprobaciones de operaciones), ADR-0051 (ejecutor aislado).

## Contexto

ADR-0025 integró la biblioteca de prompts en la plataforma, con aislamiento por organización, permisos, versiones y envío del resultado al chat normal. Dejó fuera los packs, los workflows encadenados, la evaluación y el constructor de prompts. También estableció que los workflows encadenados se apoyarían en la orquestación de agentes existente, no en un segundo motor independiente.

La siguiente fase debe recuperar esas capacidades sin reintroducir la aplicación FastAPI separada de la antigua PR #2 ni abrir un camino alternativo al modelo que evite las políticas del AI Gateway, las guardias, los límites y la auditoría.

## Objetivos

1. Permitir agrupar, distribuir e instalar prompts mediante packs versionados.
2. Permitir definir workflows secuenciales reutilizando la orquestación existente.
3. Ayudar a redactar y mejorar prompts sin sobrescribir versiones existentes.
4. Evaluar prompts y workflows con conjuntos de casos repetibles y resultados comparables.
5. Mantener el aislamiento por organización, los permisos actuales y la trazabilidad.

## Opciones

- **A. Recuperar la aplicación autónoma de la antigua PR #2.** Descartada: duplicaría API, autenticación, persistencia y despliegue, y separaría la ejecución de las políticas de la plataforma.
- **B. Añadir un motor de workflows independiente dentro de Prompt Library.** Descartada: duplicaría la orquestación de agentes y crearía otro sistema de ejecución que habría que proteger y mantener.
- **C. Evolucionar el módulo actual y construir un coordinador secuencial acotado.** Elegida: mantiene la biblioteca como módulo de la plataforma, reutiliza los perfiles, permisos, AI Gateway, controles de contenido y auditoría existentes, y añade únicamente la coordinación de etapas que hoy no existe.

## Decisión propuesta

### 1. Arquitectura y límites

- Mantener FastAPI, los módulos de negocio bajo `products/personal_ai/`, las rutas existentes de prompts y el frontend HTML/CSS/JavaScript ES Modules.
- Mantener SQLite y PostgreSQL como motores soportados. Las nuevas tablas, si se necesitan, se incorporarán mediante migraciones compatibles con ambos.
- No crear otro servicio FastAPI, autenticación, gateway, motor de agentes ni ejecutor.
- Las llamadas a modelos pasan por el AI Gateway y el flujo normal de chat. No se permite una llamada directa al proveedor desde Prompt Library.
- Los permisos `prompts:read` y `prompts:write` siguen siendo la base para lectura y modificación. Las operaciones que impliquen agentes o herramientas deberán comprobar además los permisos específicos de esos servicios.
- Cada recurso de usuario u organización queda asociado a su ámbito de propiedad. Las consultas y mutaciones validan la organización en el servidor; el identificador recibido desde el cliente nunca constituye autorización.

### 2. Prompt Packs

Un pack agrupa referencias a prompts y metadatos de distribución:

- Identificador estable, nombre, descripción, categoría, versión y autoría.
- Elementos asociados con orden explícito y versión de prompt requerida.
- Instalación idempotente por organización, actualización explícita y duplicación como pack propio.
- Exportación e importación mediante un formato versionado y validado.
- La instalación no sobrescribe silenciosamente prompts locales. Los conflictos se presentan para que el usuario elija conservar, duplicar o actualizar.
- Los packs importados se consideran datos no confiables. Se validan tamaño, esquema, versiones, identificadores, variables y límites antes de persistirlos. No contienen código ejecutable, comandos ni referencias que concedan permisos.

### 3. Workflow Builder

Un workflow es una definición versionada de pasos ordenados. La auditoría M0 confirma que hoy no existe un motor de orquestación LLM: los agentes son perfiles aplicados a una petición de chat. Por ello, M3 deberá implementar un coordinador secuencial propio dentro del módulo de producto, sin crear otro gateway ni otro ejecutor:

- Primera versión estrictamente secuencial. No incluye paralelismo, bucles, ejecución autónoma indefinida ni disparadores externos.
- Cada paso declara su prompt o perfil de agente, entradas permitidas y salidas que puede exponer al siguiente paso.
- La transferencia entre pasos utiliza un contrato de datos explícito. No se comparte automáticamente el contexto completo, los secretos ni todos los resultados previos.
- El contenido generado por un modelo y las entradas de cada paso se tratan como datos no confiables; no pueden modificar permisos ni instrucciones de sistema.
- Los pasos que usen herramientas se someten a los permisos, aprobaciones servidor-side y controles del agente correspondiente. Un workflow no puede conceder permisos por sí mismo.
- La ejecución conserva la versión exacta de la definición y de los prompts utilizados, junto con estado, tiempos y referencias de auditoría.
- La cancelación será cooperativa entre pasos. No se anunciará la interrupción inmediata de una operación ya enviada al ejecutor mientras este no disponga de cancelación segura.
- Se aplican límites configurables de pasos, tamaño de entrada y salida, duración total y consumo. Al alcanzar un límite, la ejecución termina con un estado explícito.

### 4. Prompt Builder

El constructor ayuda a crear un borrador a partir de un objetivo, contexto, restricciones, formato de salida y ejemplos opcionales.

- Genera una propuesta que el usuario puede revisar y probar.
- La prueba utiliza el flujo normal de IA y muestra el modelo/configuración usados cuando esos datos estén disponibles.
- Guardar crea un prompt nuevo o una versión nueva mediante una acción explícita.
- Nunca reemplaza automáticamente un prompt ni altera su historial.
- El contenido generado se valida con las mismas reglas de variables, longitud y permisos que los prompts editados manualmente.

### 5. Prompt Evaluation Engine

La evaluación compara versiones mediante conjuntos de casos definidos por el usuario:

- Cada caso contiene entrada, resultado esperado o criterios de evaluación y metadatos no sensibles.
- Los criterios pueden incluir formato, presencia de requisitos, exactitud verificable y límites de seguridad.
- Se registran versión del prompt/workflow, modelo, configuración disponible, fecha, resultado por caso y métricas agregadas.
- La evaluación con modelo se identifica como tal y no se presenta como una comprobación objetiva. Las pruebas deterministas se separan de las valoraciones generadas por IA.
- Las ejecuciones son reproducibles en la medida en que el proveedor y el modelo permitan fijar sus versiones y parámetros.
- Los resultados no autorizan cambios automáticos en producción ni sustituyen la revisión humana.

### 6. Persistencia y versionado

La implementación debe inspeccionar primero el esquema actual y reutilizar las tablas y servicios que ya cubran cada necesidad. No se crearán tablas duplicadas por anticipado.

Si el modelo existente no cubre los requisitos, el diseño lógico podrá incluir:

- `prompt_packs` y `prompt_pack_items`.
- `prompt_workflows` y `prompt_workflow_versions`.
- `prompt_workflow_runs` y `prompt_workflow_steps`.
- `prompt_evaluation_datasets` y `prompt_evaluation_runs`.

Las definiciones publicadas de workflows y los resultados de evaluación serán inmutables. Una modificación crea una nueva versión. Las ejecuciones históricas conservan la referencia a la versión exacta usada. La migración se numerará según el último esquema real de la rama de implementación, no según este ADR.

### 7. Seguridad, privacidad y auditoría

- Aislamiento por organización comprobado en servidor para todas las operaciones.
- Validación estricta de esquemas y límites al importar/exportar packs y al guardar workflows.
- No interpolar contenido no confiable como HTML; el frontend construye el DOM con las utilidades seguras existentes.
- No incluir credenciales, tokens ni secretos en packs, variables exportables, entradas de evaluación o registros.
- Registrar actor, organización, recurso, versión, acción, estado y marcas de tiempo. Evitar almacenar contenido sensible completo en auditoría cuando baste una referencia o resumen.
- Las instrucciones de prompts y los resultados de modelos no pueden anular las instrucciones de sistema, guardias, permisos ni políticas del gateway.
- Los workflows no ejecutan comandos ni código arbitrario. Las herramientas disponibles son únicamente las ya expuestas por la plataforma y sujetas a sus controles.

## Plan de entrega

| Hito | Alcance | Criterio de salida |
|---|---|---|
| M0 | Inspección del esquema, API, frontend, permisos y orquestación actuales | Inventario de reutilización y diseño técnico revisado; sin duplicar servicios |
| M1 | Packs y catálogo | Crear, listar, instalar, duplicar, exportar e importar con validación e idempotencia |
| M2 | Definición y editor de workflows | Crear, editar y versionar workflows secuenciales con contratos de entrada/salida |
| M3 | Ejecución e historial | Ejecutar sobre la orquestación existente, consultar pasos, límites y cancelación cooperativa |
| M4 | Prompt Builder | Generar, probar y guardar borradores sin sobrescritura silenciosa |
| M5 | Evaluación | Ejecutar datasets, comparar versiones y consultar resultados por modelo/configuración |

M0 es obligatorio antes de escribir migraciones o implementar interfaces. Cada hito se entregará en una rama y PR revisable; no se integrará directamente en `main`.

## Verificación y aceptación

- Pruebas equivalentes para SQLite y PostgreSQL cuando se añada persistencia.
- Pruebas de aislamiento entre organizaciones y de permisos por operación.
- Pruebas de importación malformada, límites, referencias inexistentes y conflictos de instalación.
- Pruebas de workflows con datos de salida no confiables, intentos de prompt injection y acceso no autorizado a herramientas.
- Pruebas de versiones inmutables, historial y repetición de ejecuciones.
- Pruebas de cancelación entre pasos y de timeouts, sin simular capacidades que el ejecutor no tenga.
- Pruebas frontend de construcción segura del DOM y ausencia de interpolación HTML insegura.
- CI satisfactoria y ausencia de regresiones en la biblioteca de prompts y el chat normal.

## Consecuencias y trade-offs

- Se recuperan capacidades que quedaron fuera de ADR-0025 sin mantener una aplicación paralela.
- La primera versión de workflows será menos flexible que un motor general: será secuencial y usará exclusivamente la orquestación existente.
- La reproducibilidad de evaluaciones depende de la disponibilidad y estabilidad de los modelos externos.
- Los límites de cancelación del ejecutor se mantienen explícitos hasta que exista una capacidad segura y verificada.
- Este ADR define la dirección y los criterios de aceptación; no declara implementadas las funcionalidades ni aprueba por sí solo cambios en producción.
