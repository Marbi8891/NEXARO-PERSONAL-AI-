# ADR-0041: Project Factory — plantillas versionadas y creación reproducible

- **Estado:** Propuesta
- **Fecha:** 2026-12-02
- **Relacionada con:** ADR-0036 (Fábrica de software, fase 1), ADR-0027 (Proyectos y contexto)

## Contexto

La fase 1 de la Fábrica gestiona encargos, requisitos, desglose de trabajo, presupuesto y propuestas. La fase 2 debe convertir un encargo o una solicitud directa en un proyecto de software inicializado, sin que la IA invente libremente la estructura ni escriba directamente en el sistema de archivos.

NEXARO dispone de proyectos y de una aplicación de escritorio en desarrollo (NEXARO IDE). La creación de proyectos debe reutilizar esos conceptos y no introducir un segundo sistema de proyectos o de workspaces.

## Decisión propuesta

### 1. Catálogo de plantillas

- Mantener un catálogo versionado de plantillas declarativas. Cada plantilla tendrá identificador estable, nombre, descripción, versión semántica, lenguajes, herramientas requeridas, parámetros, archivos de entrada y políticas de inicialización.
- Las primeras plantillas serán: Python, API FastAPI, web HTML/CSS/JavaScript, full-stack FastAPI + frontend, SaaS, Electron desktop y aplicación de IA. Las plantillas de ciberseguridad se habilitarán solo cuando definan explícitamente sus límites de uso.
- Las plantillas se almacenarán como recursos versionados del repositorio o paquetes internos revisados. No se descargará ni ejecutará una plantilla remota arbitraria.
- El catálogo permitirá filtrar por stack, tipo de proyecto y requisitos del entorno. Cada versión publicada será inmutable; actualizar una plantilla creará una versión nueva.

### 2. Flujo de creación

1. El usuario elige una plantilla y una versión, o acepta una recomendación explicada por la IA.
2. NEXARO presenta los parámetros requeridos, las herramientas que se usarán y el árbol de archivos previsto.
3. El backend valida los parámetros con un esquema estricto y genera un plan de creación determinista.
4. El usuario confirma la creación.
5. El servicio de proyectos aplica el plan dentro del workspace autorizado y registra la plantilla y su versión.
6. NEXARO ejecuta únicamente comprobaciones iniciales declaradas y permitidas por la política del proyecto.
7. El IDE abre el workspace creado y muestra el resultado.

### 3. Contrato de plantilla

Una plantilla no será código Python ejecutable ni una instrucción libre para el modelo. Será un manifiesto declarativo que describa:

- metadatos y versión;
- parámetros tipados, límites y valores predeterminados;
- archivos de texto y recursos permitidos;
- sustituciones de variables con escape y validación;
- directorios a crear;
- comandos de inicialización declarados, desactivados por defecto y sujetos a aprobación;
- comprobaciones posteriores;
- restricciones de sistema operativo y herramientas.

Los nombres de archivo y destinos se validarán como rutas relativas. Se rechazarán traversal, rutas absolutas, enlaces simbólicos que escapen del workspace, colisiones no resueltas y destinos protegidos como `.git`, secretos y configuración local.

### 4. Persistencia y trazabilidad

- Reutilizar la entidad de proyecto y el servicio de workspace existentes; no crear un modelo paralelo de proyectos.
- Guardar como metadatos del proyecto el identificador y versión de plantilla, parámetros no secretos, fecha y usuario que confirmó la creación.
- No guardar secretos en el manifiesto, parámetros de auditoría ni logs.
- La creación será idempotente por operación: un reintento no duplicará proyectos ni sobrescribirá archivos que hayan cambiado desde la previsualización.
- El plan incluirá hashes esperados y una comprobación de conflictos antes de escribir.

### 5. Integración con la Fábrica e IDE

- Un encargo podrá originar un proyecto, conservando el vínculo de propietario ya definido en ADR-0036.
- La conversión de requisitos y work items a un plan de proyecto será explícita y revisable; no se convertirán automáticamente en compromisos ni tareas ejecutables.
- El backend comunicará al IDE el identificador del workspace y el resultado de creación. El renderer no tendrá acceso directo al filesystem ni recibirá credenciales del Core.

## Alternativas descartadas

- **Generar toda la estructura libremente con el modelo:** resultados no reproducibles y riesgo de rutas o archivos inesperados.
- **Clonar repositorios arbitrarios como plantillas:** introduce una cadena de suministro no revisada y puede ejecutar hooks o scripts.
- **Permitir que cada plantilla ejecute comandos automáticamente:** convierte la selección de una plantilla en ejecución de código.
- **Crear un segundo modelo de proyectos:** duplicaría propiedad, permisos, contexto y ciclo de vida.

## Consecuencias y límites

- La primera entrega incluirá catálogo, manifiestos, validación, previsualización, creación y metadatos de procedencia.
- La ejecución de dependencias, scripts, contenedores y despliegues seguirá requiriendo aprobación independiente.
- La edición y publicación de plantillas tendrá un flujo de revisión; no se permitirá editar plantillas publicadas in situ.
- La implementación deberá inspeccionar primero los modelos y servicios actuales de proyectos y workspace, y añadir migraciones solo si los metadatos no pueden guardarse en un mecanismo existente.
- Esta ADR no autoriza la creación de recursos en la nube ni el despliegue de aplicaciones.
