# ADR-0042: Project Factory — plantillas versionadas y creación reproducible

- **Estado:** Aceptada; primera implementación en PR #84
- **Fecha:** 2026-12-02
- **Relacionada con:** ADR-0036 (Fábrica de software, fase 1), ADR-0027 (Proyectos y contexto), ADR-0043 (Patch Engine)

## Decisión

Project Factory mantiene un catálogo declarativo de plantillas versionadas. Cada versión publicada es inmutable y se identifica por `template_id`, versión semántica y SHA-256 del manifiesto completo (metadatos y archivos). Cambiar una plantilla exige publicar una versión nueva.

La primera entrega incluye tres plantillas locales, revisadas y almacenadas en el repositorio:

- `python-library@1.0.0`: paquete Python con código de ejemplo y pruebas `unittest`.
- `python-cli@1.0.0`: aplicación de consola y pruebas estándar.
- `web-static@1.0.0`: HTML, CSS y JavaScript sin dependencias externas.

Las plantillas son datos, no programas de instalación. No admiten comandos, hooks, scripts, descargas remotas ni instalación automática de dependencias. Las futuras plantillas FastAPI, SaaS, Electron, full-stack y de IA se añadirán como versiones revisadas; no se generan libremente a partir de texto del modelo.

## Flujo de creación

1. El IDE consulta el catálogo y presenta la plantilla, versión, descripción y árbol de archivos.
2. El usuario elige una plantilla y confirma el nombre del proyecto; puede vincular el workspace a un proyecto NEXARO propio.
3. El backend valida la plantilla, los nombres y las rutas, sustituye los marcadores permitidos y crea un workspace nuevo.
4. El backend escribe los archivos y registra plantilla, versión y checksum.
5. El IDE recibe el identificador del workspace y lo abre mediante la API.

La llamada explícita a `POST /api/factory/templates/{id}/{version}/instantiate` confirma la creación. No hay ejecución posterior de código ni despliegue. La apertura en el IDE queda a cargo de la fase de integración.

## Contrato y límites de la primera versión

- Identificador estable, versión, título, descripción, categoría, lenguaje, checksum y lista de archivos.
- Marcadores permitidos: `{{project_name}}` y `{{package_name}}`. El nombre se limita a letras, números, espacios, punto, guion y guion bajo.
- Máximo 50 archivos y 1 MB de contenido total; cada archivo respeta el límite del Patch Engine.
- Rutas relativas POSIX; se rechazan traversal, rutas absolutas, enlaces simbólicos, duplicados y destinos protegidos.
- No se permiten manifiestos de dependencias, Docker/Compose, claves, secretos, bases de datos ni workflows CI en los destinos de las plantillas.
- No se ejecutan scripts ni comandos. No se hace `git init`, commit, push, merge ni deploy.

## Persistencia y propiedad

Los workspaces se guardan en el volumen Docker persistente `nexaro_workspaces`, montado en `/workspaces` y accesible para escritura únicamente desde el backend. El renderer y los agentes no reciben acceso directo al filesystem.

La migración 0027 crea `factory_template_instantiations`, vinculada al workspace y a su propietario. Guarda identificador, versión y checksum de la plantilla. Los triggers de base de datos impiden asociar una instanciación a un workspace de otra persona.

## Consecuencias

- La primera entrega permite previsualizar y crear proyectos reproducibles con plantillas locales.
- La ejecución de dependencias, comandos, pruebas iniciales, contenedores y despliegues requiere una decisión y aprobación independientes.
- La publicación de nuevas versiones requiere revisión del manifiesto y sus archivos.
- La primera versión no convierte automáticamente encargos, requisitos o work items en código. Esa conversión debe generar una propuesta revisable mediante Patch Engine.
