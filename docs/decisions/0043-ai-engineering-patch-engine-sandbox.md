# ADR-0043: AI Engineering — generación de cambios, aplicación controlada y sandbox

- **Estado:** Aceptada para la implementación inicial; integración IDE y ejecución aislada pendientes
- **Fecha:** 2026-12-02
- **Relacionada con:** ADR-0004 (AI Gateway), ADR-0022 (Agentes especializados), ADR-0036 (Fábrica de software), ADR-0042 (Project Factory)

## Contexto

La fase 3 de la Fábrica requiere agentes capaces de implementar funcionalidades en proyectos reales y trabajar desde NEXARO IDE. El modelo no debe escribir directamente en el workspace ni ejecutar comandos en el host. El backend debe recibir los cambios, validarlos, presentarlos y aplicarlos después de una aprobación explícita.

Las primeras versiones del coding agent (PR #3 y #6) identificaron riesgos de autenticación, ejecución de comandos, acceso a archivos y aislamiento. No deben considerarse una base segura para habilitar ejecución general en el host.

## Decisión

### 1. Separación de responsabilidades

- **AI Core / orquestador:** planifica, selecciona agentes y modelos mediante NEXARO Router, mantiene el estado de la tarea y solicita herramientas autorizadas.
- **Agentes de ingeniería:** analizan y proponen cambios. No poseen acceso directo al filesystem del host, Docker socket, secretos ni credenciales Git.
- **Backend Patch Engine:** recibe un conjunto de cambios estructurado, valida su integridad y permisos, calcula el diff y lo aplica al workspace autorizado después de la aprobación.
- **Sandbox Runner:** ejecuta tests y comandos permitidos en un contenedor efímero aislado.
- **NEXARO IDE:** muestra el plan, el diff, los resultados y los controles de aprobación. El renderer no recibe tokens del Core ni realiza escrituras directas fuera de sus APIs limitadas.

### 2. Contrato de cambios (PatchSet)

Cada tarea producirá un PatchSet estructurado, no una respuesta Markdown que el backend deba interpretar. El contrato incluirá identificador de tarea y workspace, versión del contrato, operaciones `add`, `modify` y `delete`, rutas relativas, contenido de texto o referencia temporal de artefacto, hash del contenido propuesto, hash esperado del archivo base, resumen de intención y justificación por archivo, límites de tamaño y número de archivos.

El backend rechazará rutas absolutas, traversal, rutas duplicadas, archivos binarios no soportados, enlaces simbólicos, destinos fuera del workspace y rutas protegidas (`.git`, secretos, credenciales, archivos de configuración de seguridad y archivos de control del propio agente). Las operaciones de borrado tendrán aprobación diferenciada.

### 3. Validación y aplicación

1. El backend autentica al dispositivo y comprueba scopes, propiedad del workspace y permisos de la tarea.
2. Valida el esquema, tamaño, codificación, rutas y hashes del PatchSet.
3. Comprueba que los archivos base no han cambiado desde que el agente los leyó. Si hay conflicto, no aplica y solicita regeneración o resolución.
4. Construye un diff exacto y una vista previa por archivo.
5. Registra el PatchSet como pendiente de aprobación.
6. Tras la aprobación, crea un punto de recuperación y aplica los cambios mediante escritura atómica y control de concurrencia.
7. Verifica los hashes resultantes y registra resultado, actor, fecha y referencia de tarea.
8. Si la aplicación falla, restaura el punto de recuperación y deja constancia del fallo.

La aplicación será una operación del backend, no del renderer ni del proceso del modelo. La aprobación será vinculante a un hash concreto del PatchSet; cualquier cambio posterior invalidará esa aprobación.

### 4. Ejecución aislada

- Las pruebas se ejecutarán en contenedores efímeros por tarea, con workspace montado según política y sin montar el Docker socket.
- Sistema de archivos de imagen de solo lectura; solo el directorio de trabajo temporal será escribible.
- Red desactivada por defecto. El acceso a red, si una tarea lo necesita, requerirá política explícita y aprobación.
- Límites configurables de CPU, memoria, procesos, disco, tiempo y salida.
- Sin secretos del host, credenciales personales, variables de entorno sensibles ni acceso a otros workspaces.
- Comandos seleccionados por el backend desde perfiles declarativos revisados. No se aceptará una cadena arbitraria ejecutada mediante shell.
- La instalación de dependencias será una operación separada, con aprobación y registro de paquetes y orígenes.
- Los resultados y logs se tratarán como datos no fiables y se limitarán en tamaño.

El contenedor reduce el riesgo, pero no se considerará una frontera suficiente para ejecutar código hostil en un entorno multiusuario expuesto a Internet. Antes de ese escenario será necesaria una revisión específica de aislamiento del runtime.


### 4.1 Reutilización del Code Validation Engine existente

NEXARO ya tiene trabajo específico en Code Validation Engine (PR #60–#64, ADR-0041): validación estática, ejecución mediante `nexaro-runner`, bucle de autocorrección, API y persistencia. La Software Factory no debe crear un segundo motor de validación ni un segundo sandbox.

- El Patch Engine será responsable de validar y aplicar cambios al workspace.
- Code Validation Engine será responsable de validar el código y ejecutar pruebas en su runner aislado, una vez que su cadena de PR esté integrada y su estado se haya verificado.
- El flujo de autocorrección podrá solicitar un nuevo PatchSet usando los resultados reales de validación, pero cada nueva versión requerirá validación y aprobación propia antes de aplicarse.
- Antes de habilitar el runner desde IDE o agentes se revisará el límite de seguridad del Docker Socket Proxy y su compatibilidad con Docker Desktop en Windows. No se dará acceso al socket al agente ni al renderer.
- Si Code Validation Engine no está disponible o no supera el health check, el resultado será `NOT_EXECUTED`; nunca se presentará como validado.

### 5. Autonomía y aprobaciones

La política inicial será `approval`:

| Acción | Política inicial |
|---|---|
| Leer archivos autorizados | Permitida según permisos |
| Analizar y planificar | Automática |
| Proponer PatchSet | Automática |
| Ejecutar tests en sandbox | Automática con perfil permitido |
| Aplicar cambios | Aprobación explícita |
| Borrar archivos | Aprobación específica |
| Instalar dependencias | Aprobación explícita |
| Acceso de red | Denegado por defecto |
| Git stage / commit | Aprobación |
| Push, merge y despliegue | Aprobación separada |

La aprobación debe mostrar el diff completo, archivos afectados, comandos que se ejecutarán y permisos solicitados. No se aprobarán cambios por el mero hecho de aceptar un plan.

### 6. Comunicación e integración con NEXARO IDE

- Electron Main será el único componente desktop que gestione la credencial de dispositivo, almacenada con el mecanismo seguro del sistema operativo.
- El renderer recibirá eventos tipados de progreso, diff, aprobación y resultados, nunca el token.
- El backend será responsable de coordinar la operación entre Core, Patch Engine y Sandbox Runner.
- El usuario podrá cancelar una tarea. La cancelación detendrá el proceso y limpiará el sandbox; una aplicación ya confirmada se recuperará mediante el punto de restauración si no terminó correctamente.
- Los eventos se correlacionarán por task ID y workspace ID, sin registrar prompts completos, secretos ni contenido privado innecesario.

### 7. Git y trazabilidad

- Cada tarea trabajará en una rama dedicada o en un workspace temporal vinculado a una rama.
- El agente no tendrá permisos para hacer push, merge, cambiar protecciones ni desplegar.
- El backend podrá preparar cambios locales y mostrar estado/diff; commit, push y merge requerirán acciones aprobadas por separado.
- La auditoría conservará actor, tarea, workspace, hash del PatchSet, aprobaciones, comandos ejecutados, resultados y referencias Git, evitando almacenar secretos.

## Alternativas descartadas

- **El modelo escribe directamente en el workspace:** no permite imponer validación previa, control de concurrencia ni aprobación vinculada al contenido.
- **El renderer aplica los cambios:** expone operaciones privilegiadas a la capa de presentación.
- **Ejecutar comandos en el host mediante una allowlist superficial:** intérpretes, gestores de paquetes y herramientas de build pueden ejecutar código arbitrario.
- **Dar acceso al Docker socket al agente:** equivale en la práctica a conceder control sobre el host.
- **Aprobar una tarea sin fijar el hash del PatchSet:** permite que el contenido cambie después de la revisión.

## Consecuencias y trabajo pendiente

- La implementación se dividirá en PatchSet schema, Patch Engine, aprobaciones, sandbox, eventos y Git.
- Antes de implementar se auditarán las rutas de coding agent existentes, el runtime de agentes, la autenticación desktop y el servicio de workspace. Se reutilizarán solo componentes que superen la revisión.
- Se requerirán pruebas de traversal, symlinks, carreras de escritura, hash obsoleto, replay de aprobación, cancelación, límites de recursos, aislamiento de red y acceso entre usuarios.
- No se habilitará ejecución autónoma en el host ni despliegue automático en esta fase.


## Estado de implementación (2026-12-02)

- PR #82 sustituye el Docker Socket Proxy por un broker con allowlist de rutas y validación de la especificación de creación. Requiere CI y pruebas en Docker Desktop para Windows antes de habilitar agentes autónomos.
- PR #83 implementa la API de workspaces y PatchSets, hash de aprobación, diffs, escritura atómica, snapshots, rollback y recuperación tras reinicio. Añade migración 0026 y pruebas de privacidad, symlinks, conflictos y rollback.
- El contrato implementado en v1 admite operaciones `add`, `modify` y `delete` con contenido UTF-8 en línea. No admite artefactos binarios ni comandos.
- Todos los cambios, incluidos los borrados, usan aprobación explícita del mismo hash. Una confirmación separada para borrados aún no está implementada.
- Los workspaces se guardan en el volumen persistente `nexaro_workspaces` bajo `/workspaces`; el backend es el único escritor. La sincronización con carpetas del host queda fuera de esta entrega.
- La integración del Core/agentes y la interfaz de revisión/aprobación en NEXARO IDE corresponden a la fase 5. No se ha habilitado ejecución autónoma ni despliegue.


## Integración IDE y generación de propuestas (PR #87)

- El IDE emparejado puede listar y crear workspaces, previsualizar plantillas, instanciar proyectos y leer archivos mediante IPC de Electron Main. El token de dispositivo no se expone al renderer.
- La generación de código ocurre en el backend: el IDE envía una instrucción y rutas seleccionadas; el backend lee esos archivos, invoca NEXARO Router con la tarea `coder` y crea un PatchSet pendiente. El renderer no recibe ni reenvía código generado para que el backend lo escriba.
- Solo se incluye el contenido de los archivos seleccionados y el prompt. El contexto está limitado a 24.000 caracteres. Los archivos fuente se tratan como datos no confiables.
- El proveedor es local por defecto. Si `AI_ALLOW_CLOUD=true`, el usuario debe marcar la casilla de consentimiento y confirmar un diálogo nativo antes de enviar el contexto a cloud.
- La revisión muestra el diff. Electron Main vuelve a consultar el PatchSet, compara el hash esperado y presenta un diálogo nativo con resumen, operaciones, diff y SHA-256. Solo al confirmar se llama a aprobación y aplicación.
- Los dispositivos antiguos deben volver a emparejarse para recibir scopes `workspaces:*`, `patches:*` y `factory:instantiate`. La pantalla web de emparejamiento muestra los permisos solicitados.
- El IDE no ofrece terminal ni ejecución de comandos para workspaces remotos. La ejecución de agentes queda deshabilitada hasta que el Docker Broker y el sandbox superen CI y pruebas en Docker Desktop.
