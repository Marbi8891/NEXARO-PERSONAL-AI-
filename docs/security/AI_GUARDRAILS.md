# NEXARO AI Guardrails

Estado: primera implementación en la rama `security/ai-guardrails`. Pendiente de CI y revisión antes de integrar.

## Controles ya presentes en `main`

La auditoría no parte de cero. La aplicación ya aplica controles en varias capas:

- FastAPI autentica las operaciones y comprueba el origen de las peticiones que cambian estado.
- Los permisos de agentes y herramientas se verifican en el backend. El catálogo actual de herramientas de los agentes solo incluye consulta de documentos; el modelo no recibe acceso directo a terminal ni a procesos del host.
- El historial de conversaciones se filtra por el usuario autenticado antes de enviarlo al proveedor.
- Los documentos y adjuntos se transmiten como contenido de usuario, con delimitadores neutralizados; no pueden crear un mensaje de sistema.
- El prompt común establece jerarquía de instrucciones y trata documentos y texto citado como datos no confiables.
- El AI Gateway limita entrada, salida, tiempo y reintentos; la nube permanece desactivada por defecto.
- Docker ejecuta el backend como usuario no root, con raíz de solo lectura, capacidades retiradas, `no-new-privileges` y límites de recursos.

Estos controles reducen el riesgo, pero las instrucciones del prompt no sustituyen a las comprobaciones del backend.

## Nuevo analizador estático

La primera fase añade `POST /api/security/code/analyze`.

- Requiere una sesión autenticada y un origen permitido.
- Usa el límite de peticiones/concurrencia del chat y limita el código a 20.000 caracteres.
- Analiza Python mediante AST sin importar ni ejecutar el código.
- Reconoce ciertos lanzadores de procesos, ejecución dinámica, deserialización de riesgo, comandos destructivos y cadenas Base64 imprimibles.
- Para shell, Bash y PowerShell aplica reglas heurísticas acotadas.
- No llama a Ollama ni a ningún otro modelo.
- La auditoría guarda solo lenguaje, nivel de riesgo y número de hallazgos. No guarda el código ni el payload.
- Devuelve siempre `execution_performed=false` y `execution_authorized=false`.

### Interpretación

| Resultado | Significado |
|---|---|
| `none` | No se han encontrado indicadores cubiertos por las reglas |
| `low` | Análisis incompleto o sintaxis no parseable |
| `medium` | Patrón que requiere revisión; por ejemplo, un comando destructivo como texto |
| `high` | Ejecución dinámica, deserialización de riesgo o payload destructivo codificado |
| `critical` | Comando destructivo conectado a un punto de ejecución o presente como comando de shell |

`block_execution` es una recomendación del análisis, no un permiso ni un mecanismo de ejecución. El endpoint no puede autorizar ni lanzar procesos.

## Fases 2 y 3: Prompt Injection Guard y LLM Output Guard

La segunda iteración añade:

- Refuerzo del prompt de sistema: documentos, adjuntos, resultados de herramientas y citas se consideran datos no confiables aunque simulen mensajes de sistema o autorizaciones.
- Neutralización de etiquetas de apertura y cierre `<adjunto>` dentro del texto extraído, para impedir que el archivo falsifique los límites del bloque.
- Nuevo `products/personal_ai/llm_guard.py`: inspección de la respuesta del proveedor antes de devolverla.
- Límite de 50.000 caracteres para la salida del modelo.
- Inspección de bloques de código Python, shell, Bash y PowerShell. Bloquea respuestas que contengan comandos destructivos clasificados como críticos por el analizador estático.
- En chat no streaming, la respuesta se inspecciona antes de guardarse y devolverse.
- En streaming, se acumula la respuesta completa, se inspecciona y solo entonces se emite. Esto añade latencia y elimina el streaming token a token, pero evita filtrar un bloque peligroso antes de terminar el análisis.
- Las respuestas parciales canceladas o interrumpidas no se guardan en el historial porque no han pasado la inspección final.

El Output Guard es una barrera adicional, no un motor de políticas completo. No determina si las afirmaciones del modelo son ciertas y no bloquea texto peligroso fuera de bloques de código, porque el chat no ejecuta texto ni ofrece herramientas de ejecución arbitrarias.

## Límites conocidos

- Es un analizador heurístico, no un motor antimalware ni un análisis de comportamiento.
- Puede producir falsos positivos y falsos negativos.
- La decodificación Base64 se limita a cadenas literales pequeñas y UTF-8 imprimible; no sigue transformaciones arbitrarias ni múltiples capas.
- No analiza dependencias, macros, binarios, JavaScript, Java, SQL ni PowerShell semánticamente.
- El Output Guard solo inspecciona bloques de código con etiquetas de lenguaje reconocidas; no certifica el resto de la respuesta.
- Un resultado sin hallazgos no demuestra que el código sea seguro.
- No se debe usar esta salida como única condición para ejecutar código.

## Patch Engine: propuesta y aprobación

La primera parte del Patch Engine está implementada en `products/factory/patches.py` y en las rutas `/api/factory/projects/{project_id}/patchsets`.

- El contrato acepta exclusivamente `add`, `modify` y `delete`; valida rutas relativas POSIX, NFC, nombres reservados, traversal, rutas protegidas, duplicados y límites de tamaño.
- `modify` y `delete` requieren el SHA-256 del archivo base esperado. El hash canónico de la propuesta queda ligado al propietario y al proyecto, y cubre el contenido y todas las operaciones.
- El registro queda vinculado al propietario del proyecto. El usuario revisa el contenido y aprueba el SHA-256 exacto; la base de datos impide alterar la propuesta o su aprobación.
- Aprobar no aplica archivos ni autoriza ejecución. Las respuestas incluyen `application_enabled=false` y `execution_enabled=false`.

No hay todavía una relación segura entre los proyectos personales y un directorio de workspace. Por eso no se implementa una ruta de aplicación ni de ejecución. La siguiente entrega debe resolver esa relación, verificar los hashes reales y aplicar mediante operaciones atómicas y seguras frente a symlinks y carreras de rutas. Las pruebas seguirán deshabilitadas hasta que se conecte un Sandbox Runner revisado.

## Siguientes fases

1. Ampliar la batería de pruebas con casos positivos, negativos y falsos positivos, y ejecutar Ruff, Mypy, Bandit y cobertura.
2. Añadir análisis de salida del modelo y validación de propuestas de herramientas. La salida del LLM debe seguir siendo dato no confiable.
3. Mantener herramientas con lista permitida, permisos mínimos y aprobación explícita para cada acción con efectos.
4. Si NEXARO necesita ejecutar código para Code Validation o Software Factory, reutilizar el Code Validation Engine y su sandbox ya definidos en el proyecto. No crear un segundo runner. El sandbox debe estar aislado, sin red por defecto, sin Docker socket, con límites de CPU/memoria/PIDs/tiempo, sistema de archivos temporal y destrucción al finalizar.
5. Separar análisis, aprobación, ejecución, escritura en workspace, Git push, merge y despliegue. Ningún permiso debe heredarse automáticamente del anterior.

No activar ejecución automática de código como parte de esta fase.
