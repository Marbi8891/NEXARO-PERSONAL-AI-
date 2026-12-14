# ADR-EAP-005: Servidores MCP en contenedores propios, por socket Unix

- **Estado:** Aceptada. El propietario eligió la opción C el 2026-12-14; la implementación es de M6b.
- **Fecha:** 2026-12-14
- **Relacionada:** ADR-0051 (ejecutor sin socket de Docker), ADR-EAP-002 (motor) y M6 (registro de
  herramientas).

## Contexto

M6 dejó el registro de herramientas y un único punto de autorización. Faltaba decidir dónde
corren los procesos de los servidores MCP stdio. Ejecutar esos servidores es ejecutar código
ajeno, a menudo con necesidad de red o de ficheros.

## Opciones

| | Opción | Ventaja | Problema |
|---|---|---|---|
| A | Dentro del backend | Lo más sencillo | Tendrían los permisos del backend: base de datos, secretos y red |
| B | En el ejecutor (ADR-0051), sin red | Lo más aislado | La mayoría de servidores MCP útiles necesitan red o ficheros |
| **C** | **Un contenedor por servidor** | Cada uno declara su red y sus volúmenes | Más piezas en Compose |

## Decisión: C, con estas reglas

1. **Transporte:** el stdio del servidor se expone por un socket Unix (`infrastructure/mcp/bridge.py`
   o `socat`) en un volumen que **solo** comparten ese servidor y el backend. Así se consigue:
   - no hay red entre el backend y los servidores;
   - el backend no tiene socket de Docker;
   - no hay superficie SSRF: `MCP_SERVERS` solo acepta sockets bajo `/run/mcp/`, y la aplicación
     no arranca si la configuración no es válida.
2. **Quién crea los contenedores:** los declara quien administra la instancia, en Compose. La
   interfaz no los crea, porque eso exigiría dar Docker al backend.
3. **Del descubrimiento a la ejecución**, cada paso con su responsable:
   - **Descubrimiento:** `tools/list` deja cada herramienta como `unclassified`. Un esquema que el
     validador no puede comprobar la deja `unsupported`.
   - **Clasificación (administrador de plataforma):** categoría, riesgo, efectos, idempotencia,
     permiso y tiempo máximo convierten la herramienta en un `ToolContract`. Se aplican las reglas
     del contrato; por ejemplo, lo que escribe tiene efectos.
   - **Cambio de esquema:** si cambia el esquema de entrada, la herramienta vuelve a
     `unclassified` y pierde su contrato.
   - **Activación (organización):** desactivada por defecto, aunque sea de lectura, porque es
     código ajeno.
   - **Concesión (agente):** explícita, mediante `registry_tools` en la versión del agente.
   - **Ejecución:** pasa por el mismo `authorize` que cualquier otra herramienta, en cada paso.
4. **Semántica de fallos:**
   - Si no se pudo conectar ni inicializar, se sabe que no hubo efecto (se puede reintentar).
   - Si el fallo llega después de enviar la llamada, el efecto es incierto (no se repite).
   - Si el servidor devuelve `isError` y la herramienta tiene efectos, el resultado es incierto.

## Consecuencias

- **Concesión:** `agent_versions.registry_tools` (migración 0035) también permite conceder
  `python.*` cuando lleguen sus manejadores (Fábrica F1).
- **Por instancia:** `mcp_tools` es una tabla de la instancia, sin `organization_id`, porque los
  servidores también lo son. La activación sí es por organización.
- **Ejemplo de Compose:** `infrastructure/mcp/compose.mcp.example.yaml` no se ha probado con Docker
  real (**VERIFY**: permisos del volumen del socket con un uid sin privilegios).
- **Fuera de alcance:**
  - Servidores MCP remotos (HTTP). Si llegan, usarán la defensa SSRF de `career/fetch.py`.
  - Recursos y prompts de MCP: solo se usan herramientas.
