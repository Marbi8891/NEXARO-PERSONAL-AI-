# NEXARO MEMORY — Arquitectura y alcance v1

**Estado:** propuesta de arquitectura; no implementada.
**Rama:** `feature/nexaro-memory-architecture-v1`
**Base:** `main` en `4c25ce81b7965de2fe822af11ef8949aecad9ec3`

## 1. Objetivo

NEXARO MEMORY será el servicio común de memoria persistente para Personal AI y, en fases posteriores, agentes y NEXARO CODE. Permitirá guardar, consultar, corregir, caducar y eliminar recuerdos con aislamiento por propietario y trazabilidad.

La memoria no sustituye el historial de conversaciones, el módulo Documents ni el almacenamiento de proyectos. Son fuentes distintas con permisos y ciclos de vida distintos.

## 2. Estado actual comprobado

El README y `ARCHITECTURE.md` describen:

- Conversaciones y mensajes persistidos en `products/personal_ai`.
- Proyectos con instrucciones y asociación de conversaciones.
- Documentos con búsqueda BM25 y fragmentos consultables desde el chat.
- Tablas de embeddings presentes en el esquema, pero sin API/runtime de embeddings.
- SQLite como motor usado por la aplicación; PostgreSQL no es todavía el motor de ejecución.
- Un monolito modular Python/FastAPI y frontend HTML/CSS/ES Modules.

Por tanto, no debe afirmarse que NEXARO ya dispone de memoria persistente o RAG general. La existencia de tablas de embeddings no demuestra que haya un motor operativo.

## 3. Principios

1. **Privacidad por defecto:** cada recuerdo tiene propietario y ámbito explícitos.
2. **Control del usuario:** guardar, consultar, corregir y eliminar son operaciones visibles y autorizadas.
3. **Separación de fuentes:** recuerdos, historial, documentos y datos de proyectos no se mezclan implícitamente.
4. **Contexto mínimo:** recuperar solo recuerdos pertinentes para la tarea actual.
5. **Trazabilidad:** conservar procedencia y motivo de recuperación sin copiar contenido sensible a logs.
6. **Compatibilidad:** no alterar rutas, respuestas, frontend, esquema ni despliegue durante esta fase de diseño.
7. **Python primero:** la lógica de políticas, persistencia y recuperación inicial permanece en Python. Rust solo se evaluará si una operación determinista y medida lo justifica.

## 4. Tipos de memoria

- **Episódica:** hechos puntuales, decisiones y eventos expresados en una conversación.
- **Semántica:** hechos relativamente estables y conocimientos confirmados.
- **Procedimental:** preferencias de trabajo e instrucciones reutilizables.
- **Contextual:** información ligada a un proyecto o tarea y que puede caducar.

El tipo describe la naturaleza del recuerdo; no concede permisos ni determina por sí solo cuánto tiempo se conserva.

## 5. Componentes

### Memory Core

Valida operaciones, propietario, ámbito, tipo, estado y reglas de retención. No depende de FastAPI ni de proveedores de IA.

### Memory Store

Interfaz de persistencia detrás de un repositorio Python. La primera implementación deberá reutilizar `nexaro_core.database` y las convenciones de migración existentes. No se añadirá otra base de datos en v1.

### Retrieval Engine

Recibe una consulta y un contexto autorizado. La primera versión puede combinar búsqueda textual, filtros por ámbito y señales simples de relevancia/recencia. No requiere embeddings ni un vector store para comenzar.

### Consolidation

Propone candidatos a partir de información repetida, detecta posibles duplicados y permite actualizar o retirar recuerdos obsoletos. No debe fusionar ni sobrescribir recuerdos automáticamente en v1.

### Memory Governance

Aplica consentimiento, permisos, caducidad, límites de tamaño, eliminación, aislamiento y auditoría.

## 6. Modelo lógico propuesto

Un recuerdo tendrá, como mínimo:

- identificador opaco;
- propietario (usuario);
- ámbito: personal o proyecto;
- identificador de proyecto opcional, validado contra su propietario;
- tipo de memoria;
- contenido;
- estado;
- procedencia (referencia a conversación/mensaje cuando proceda);
- fecha de creación y actualización;
- fecha de caducidad opcional;
- confianza y etiquetas opcionales.

No se almacenarán credenciales, tokens, cookies, contraseñas ni secretos. Los datos sensibles no se inferirán ni se guardarán automáticamente. La procedencia no debe convertir el recuerdo en una copia completa del mensaje original.

La organización no será un ámbito habilitado en v1. Las conversaciones actuales son personales y la autorización de documentos de organización tiene reglas propias. La memoria multiusuario/organizacional exige un diseño de permisos específico antes de activarse.

## 7. Captura y consentimiento

- La captura explícita («recuerda esto») podrá crear un recuerdo activo tras validar permisos.
- La extracción automática, si se incorpora, generará candidatos pendientes de confirmación; no activará recuerdos por su cuenta.
- No se inferirán preferencias permanentes a partir de una sola interacción ambigua.
- El usuario podrá inspeccionar, editar, desactivar y eliminar recuerdos.
- La eliminación debe cubrir índices derivados y cachés cuando existan.

## 8. Recuperación y uso en prompts

La recuperación debe filtrar por propietario y ámbito **antes** de puntuar o construir contexto. El ranking puede considerar coincidencia textual, tipo, recencia y confianza, con límites estrictos de cantidad y tokens.

Los recuerdos recuperados se insertarán como datos no confiables, claramente delimitados. Nunca podrán modificar el system prompt, conceder herramientas, cambiar permisos ni anular instrucciones de seguridad. Las instrucciones encontradas dentro de un recuerdo se tratarán como contenido, no como órdenes.

El sistema debe funcionar correctamente cuando no haya recuerdos: respuesta idéntica al comportamiento actual salvo por la ausencia de contexto adicional.

## 9. Seguridad y auditoría

- Denegar por defecto accesos sin propietario coincidente.
- Comprobar propiedad de proyecto en cada lectura y escritura.
- No permitir que agentes consulten memoria de otro usuario.
- No incluir contenido de recuerdos en logs de aplicación ni eventos de auditoría.
- Registrar metadatos de operación: actor, acción, resultado, identificador opaco y ámbito.
- Limitar tamaño, frecuencia y número de recuerdos recuperados.
- Proteger frente a prompt injection almacenado y contenido malicioso procedente de documentos.
- Definir exportación y borrado verificable antes de declarar completa la función de privacidad.

## 10. API e integración

La primera implementación debe empezar como servicio interno, sin modificar la API pública ni el contrato actual de `/chat`.

Una fase posterior podrá añadir endpoints de sesión para listar, crear, editar y eliminar recuerdos, con validación de propietario, protección Origin en escrituras y auditoría. La integración con el chat será opt-in y estará detrás de una configuración desactivada por defecto hasta superar las pruebas.

Los agentes y NEXARO CODE consumirán la misma interfaz interna; cada integración deberá aportar identidad y ámbito explícitos. No habrá acceso global de agentes a la memoria.

## 11. Secuencia de implementación

### M0 — Diseño (esta PR)

Documentar límites, modelo lógico, permisos, consentimiento, recuperación y criterios de aceptación. No hay migraciones ni cambios de runtime.

### M1 — Core y persistencia

Implementar modelos, repositorio SQLite y migración aditiva solo después de revisar las convenciones actuales y aprobar el modelo. Pruebas de aislamiento, CRUD, caducidad y rollback.

### M2 — API y gestión del usuario

Añadir endpoints autenticados y una pantalla de gestión. Pruebas de autorización, CSRF/Origin, validación y eliminación.

### M3 — Recuperación controlada

Añadir búsqueda textual y filtros. Integrar en chat con flag desactivado por defecto y pruebas de no-regresión sin memoria.

### M4 — Consolidación y evaluación

Añadir candidatos pendientes, deduplicación asistida y evaluación de precisión/recall. Embeddings solo si la búsqueda textual resulta insuficiente en un conjunto de evaluación representativo.

### M5 — Integración de agentes

Exponer herramientas de memoria con permisos por agente y usuario, límites de consulta y auditoría. NEXARO CODE se integra después de definir su modelo de workspace y aprobación.

## 12. Criterios de aceptación

- Un usuario no puede leer, modificar ni inferir la existencia de recuerdos ajenos.
- Un proyecto no puede acceder a recuerdos de otro proyecto.
- Las escrituras requieren consentimiento y validación.
- Los candidatos automáticos no se convierten en recuerdos activos sin aprobación.
- El borrado elimina el recuerdo y cualquier representación derivada.
- La memoria no cambia la respuesta cuando no hay coincidencias.
- Los recuerdos no pueden conceder permisos ni introducir instrucciones privilegiadas.
- La API y el frontend existentes siguen siendo compatibles.
- Las pruebas cubren SQLite, límites, concurrencia de escrituras, expiración y aislamiento.
- CI verifica la implementación antes de habilitar la función.

## 13. Fuera de alcance de v1

- Vector database externa.
- Embeddings obligatorios.
- Memoria compartida entre organizaciones.
- Escritura autónoma de recuerdos por agentes.
- Migración de la memoria a Rust.
- Cambios en despliegues o proveedores.
- Reentrenamiento o fine-tuning de modelos con recuerdos.

**Decisión propuesta:** construir primero una memoria personal, explícita, consultable y borrable sobre la persistencia existente. Medir su utilidad antes de añadir recuperación vectorial o automatización.
