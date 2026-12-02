# ADR-0042: AI Engineering — generación de cambios, aplicación controlada y sandbox

- **Estado:** Aceptada para el ciclo de propuesta y aprobación; aplicación en workspace y sandbox pendientes
- **Fecha:** 2026-12-02
- **Relacionada con:** ADR-0004 (AI Gateway), ADR-0022 (Agentes especializados), ADR-0036 (Fábrica de software), ADR-0041 (Project Factory)

## Contexto

La fase 3 de la Fábrica requiere agentes capaces de implementar funcionalidades en proyectos reales y trabajar desde NEXARO IDE. El modelo no debe escribir directamente en el workspace ni ejecutar comandos en el host. El backend debe recibir los cambios, validarlos, presentarlos y aplicarlos después de una aprobación explícita.

Las primeras versiones del coding agent (PR #3 y #6) identificaron riesgos de autenticación, ejecución de comandos, acceso a archivos y aislamiento. No deben considerarse una base segura para habilitar ejecución general en el host.

## Decisión propuesta

### 1. Separación de responsabilidades

- **AI Core / orquestador:** planifica, selecciona agentes y modelos mediante NEXARO Router, mantiene el estado de la tarea y solicita herramientas autorizadas.
- **Agentes de ingeniería:** analizan y proponen cambios. No poseen acceso directo al filesystem del host, Docker socket, secretos ni credenciales Git.
- **Backend Patch Engine:** recibe un conjunto de cambios estructurado, valida su integridad y permisos, calcula el diff y lo aplica al workspace autorizado después de la aprobación.
- **Sandbox Runner:** ejecuta tests y comandos permitidos en un contenedor efímero aislado.
- **NEXARO IDE:** muestra el plan, el diff, los resultados y los controles de aprobación. El renderer no recibe tokens del Core ni realiza escrituras directas fuera de sus APIs limitadas.

### 2. Contrato de cambios (PatchSet)

Cada tarea producirá un PatchSet estructurado, no una respuesta Markdown que el backend deba interpretar. El contrato incluirá:

- identificador de tarea y workspace;
- versión del contrato;
- operaciones `add`, `modify` y `delete` con rutas relativas;
- contenido de texto codificado de forma explícita o referencia temporal de artefacto;
- hash del contenido propuesto y hash esperado del archivo base;
- resumen de intención y justificación por archivo;
- límites de tamaño y número de archivos.

El backend rechazará rutas absolutas, traversal, rutas duplicadas, archivos binarios no soportados, enlaces simbólicos, destinos fuera del workspace y rutas protegidas (`.git`, secretos, credenciales, archivos de configuración de seguridad y archivos de control del propio agente). Las operaciones de borrado tendrán aprobación diferenciada.

### 3. Validación y aplicación

1. El backend autentica al dispositivo y comprueba los scopes, la propiedad del workspace y los permisos de la tarea.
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
- Red desactivada por defecto. El acceso a red, si una tarea lo necesita, requerirá una política explícita y aprobación.
- Límites configurables de CPU, memoria, procesos, disco, tiempo y salida.
- Sin secretos del host, credenciales personales, variables de entorno sensibles ni acceso a otros workspaces.
- Comandos seleccionados por el backend desde perfiles declarativos revisados. No se aceptará una cadena arbitraria ejecutada mediante shell.
- La instalación de dependencias será una operación separada, con aprobación y registro de paquetes/orígenes.
- Los resultados y logs se tratarán como datos no fiables y se limitarán en tamaño.

El contenedor reduce el riesgo, pero no se considerará una frontera suficiente para ejecutar código hostil en un entorno multiusuario expuesto a Internet. Antes de ese escenario será necesaria una revisión específica de aislamiento del runtime.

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

## Primera implementación: PatchSet y aprobación

La primera entrega añade el control de propuestas sin habilitar escrituras ni ejecución:

- El backend acepta operaciones estructuradas `add`, `modify` y `delete`; no interpreta Markdown ni texto libre como instrucciones de escritura.
- Cada ruta debe ser relativa, POSIX y normalizada en Unicode NFC. Se rechazan traversal, rutas absolutas, separadores Windows, nombres reservados, rutas duplicadas sin distinguir mayúsculas, `.git`, variantes `.env.*`, directorios de secretos y extensiones de claves/credenciales.
- Las operaciones `modify` y `delete` requieren el SHA-256 esperado del archivo base. `add` no admite hash base.
- Se limitan a 25 operaciones, 100.000 caracteres por archivo y 1 MB de contenido total; el JSON serializado también tiene límite.
- El backend calcula un SHA-256 canónico ligado al propietario y al proyecto, que cubre tarea, operaciones, rutas, hashes base y contenido. La propuesta queda almacenada como inmutable.
- El propietario del proyecto puede consultar el contenido propuesto y aprobar enviando el hash exacto. Una aprobación repetida, con hash distinto o sobre una propuesta no pendiente se rechaza.
- La base de datos comprueba que el proyecto pertenece al mismo propietario y protege la propuesta y los metadatos de aprobación frente a cambios posteriores.

**Límite actual:** no existe todavía un resolver de proyectos a directorios de workspace seguro. Por eso esta entrega no aplica PatchSets, no comprueba aún hashes contra archivos reales, no crea directorios, no sigue symlinks y no ejecuta pruebas. La API devuelve explícitamente `application_enabled=false` y `execution_enabled=false`. La siguiente fase debe incorporar el resolver y la aplicación atómica con descriptores de directorio, comprobación de symlinks y rollback antes de habilitar escritura.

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
